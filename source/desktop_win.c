// Windows desktop host for CPython 3.14. The updater uses the same environment policy.
#define _WIN32_WINNT 0x0a00
#include <windows.h>
#include <wincrypt.h>
#include <stdint.h>
#include <stdio.h>
#include <wchar.h>
#include <stdlib.h>

typedef struct PyInitConfig Config;
#define BIND(ret, symbol, args) \
    ret (*symbol) args = (void *)GetProcAddress(dll, #symbol); \
    if (!symbol) return 111

static char *utf8(const wchar_t *s) {
    int n = WideCharToMultiByte(CP_UTF8, WC_ERR_INVALID_CHARS, s, -1, NULL, 0, NULL, NULL);
    char *p = n ? malloc(n) : NULL;
    if (!p || !WideCharToMultiByte(CP_UTF8, WC_ERR_INVALID_CHARS, s, -1, p, n, NULL, NULL))
        exit(112);
    return p;
}

// CPython checks PYTHON_JIT before executing any Python. Remove other startup
// variables before loading its DLL. Never read modules from PATH, cwd or site.
static int clean_environment(void) {
    wchar_t value[2];
    int off = GetEnvironmentVariableW(L"MINING_FLEET_JIT", value, 2) == 1 && *value == L'0';
    wchar_t *env = GetEnvironmentStringsW();
    if (!env) return 0;
    for (wchar_t *item = env; *item; item += wcslen(item) + 1) {
        if (!_wcsnicmp(item, L"_PYTHON", 7) || !_wcsnicmp(item, L"PYTHON", 6) || !_wcsnicmp(item, L"__PYVENV_LAUNCHER__=", 20)
            || !_wcsnicmp(item, L"TCL", 3) || !_wcsnicmp(item, L"TK_", 3)) {
            wchar_t *eq = wcschr(item, L'=');
            if (!eq) return 0;
            wchar_t *name = _wcsdup(item);
            if (!name) return 0;
            name[eq - item] = 0;
            int cleared = SetEnvironmentVariableW(name, NULL);
            free(name);
            if (!cleared) return 0;
        }
    }
    FreeEnvironmentStringsW(env);
    // Synchronize the UCRT environment cached before CPython initialization.
    HMODULE crt = LoadLibraryExW(L"ucrtbase.dll", NULL, LOAD_LIBRARY_SEARCH_SYSTEM32);
    if (!crt) return 0;
    int (*putenv_s)(const char *, const char *) = (void *)GetProcAddress(crt, "_putenv_s");
    if (!putenv_s || putenv_s("PYTHON_JIT", off ? "0" : "1") != 0) return 0;
    return SetEnvironmentVariableW(L"PYTHON_JIT", off ? L"0" : L"1");
}

// CPython 3.14.11 x64 (regular GIL build). Check bytes before DllMain.
static int pinned_python(HANDLE file) {
    static const BYTE pin[32] = {
        0xb1,0x97,0x41,0x9f,0xe8,0x56,0x54,0x9a,0x36,0x15,0xd2,0x04,0x0d,0xe3,0x86,0xac,
        0xa0,0x89,0xb8,0xc4,0xa7,0x69,0x05,0x07,0x9d,0xd2,0xfe,0xd2,0xba,0xd5,0x28,0xb4
    };
    HCRYPTPROV provider = 0;
    HCRYPTHASH hash = 0;
    BYTE buf[32768], value[32];
    DWORD got, len = sizeof(value);
    int valid = 0;
    if (!CryptAcquireContextW(&provider, NULL, NULL, PROV_RSA_AES, CRYPT_VERIFYCONTEXT))
        return 0;
    if (CryptCreateHash(provider, CALG_SHA_256, 0, 0, &hash)) {
        while (ReadFile(file, buf, sizeof(buf), &got, NULL)) {
            if (!got) {
                valid = CryptGetHashParam(hash, HP_HASHVAL, value, &len, 0) &&
                        len == sizeof(pin) && !memcmp(value, pin, len);
                break;
            }
            if (!CryptHashData(hash, buf, got, 0)) break;
        }
        CryptDestroyHash(hash);
    }
    CryptReleaseContext(provider, 0);
    return valid;
}

static HMODULE verified_python(const wchar_t *path) {
    wchar_t actual[32768];
    HANDLE file = CreateFileW(path, GENERIC_READ, FILE_SHARE_READ, NULL,
                              OPEN_EXISTING, FILE_FLAG_SEQUENTIAL_SCAN, NULL);
    if (file == INVALID_HANDLE_VALUE) return NULL;
    HMODULE result = NULL;
    DWORD length = GetFinalPathNameByHandleW(file, actual, 32768, 0);
    if (length && length < 32768 && length == wcslen(path) + 4 &&
        !_wcsicmp(actual + 4, path) && pinned_python(file))
        result = LoadLibraryExW(path, NULL, LOAD_LIBRARY_SEARCH_SYSTEM32 | LOAD_LIBRARY_SEARCH_USER_DIRS);
    if (result) {
        DWORD loaded = GetModuleFileNameW(result, actual, 32768);
        if (!loaded || loaded >= 32768 || _wcsicmp(actual, path)) {
            FreeLibrary(result);
            result = NULL;
        }
    }
    CloseHandle(file);
    return result;
}

// CPython also recognizes pyvenv.cfg one level above the executable.
// An access error is not proof of absence. Only probe these two fixed paths.
static int no_venv_marker(const wchar_t *root, size_t length) {
    wchar_t marker[MAX_PATH];
    int written = swprintf(marker, MAX_PATH, L"%.*ls\\pyvenv.cfg", (int)length, root);
    if (written <= 0 || written >= MAX_PATH) return 0;
    if (GetFileAttributesW(marker) != INVALID_FILE_ATTRIBUTES) return 0;
    return GetLastError() == ERROR_FILE_NOT_FOUND;
}

static HMODULE registered_runtime(HKEY hive) {
    static const wchar_t key[] = L"Software\\Python\\PythonCore\\3.14\\InstallPath";
    wchar_t root[MAX_PATH], dll[MAX_PATH];
    DWORD size = sizeof(root);
    if (RegGetValueW(hive, key, NULL, RRF_RT_REG_SZ | RRF_SUBKEY_WOW6464KEY,
                     NULL, root, &size) != ERROR_SUCCESS) return NULL;
    size_t n = wcslen(root);
    if (n < 4 || n > MAX_PATH - 24 || root[1] != L':' || root[2] != L'\\')
        return NULL;
    wchar_t drive[] = {root[0], L':', L'\\', 0};
    if (GetDriveTypeW(drive) != DRIVE_FIXED) return NULL;
    if (root[n-1] == L'\\') root[n-1] = 0;
    const wchar_t *leaf = wcsrchr(root, L'\\');
    if (!leaf || !leaf[1] || !_wcsicmp(leaf + 1, L"Scripts") ||
        !no_venv_marker(root, wcslen(root)) ||
        !no_venv_marker(root, (size_t)(leaf - root))) return NULL;
    swprintf(dll, MAX_PATH, L"%ls\\python.exe", root);
    DWORD attributes = GetFileAttributesW(dll);
    if (attributes == INVALID_FILE_ATTRIBUTES ||
        (attributes & (FILE_ATTRIBUTE_DIRECTORY | FILE_ATTRIBUTE_REPARSE_POINT))) return NULL;
    swprintf(dll, MAX_PATH, L"%ls\\python314.dll", root);
    return verified_python(dll);
}

int wmain(int argc, wchar_t **argv) {
    static wchar_t exe[32768], home[32768], full[32768];
    DWORD n = GetModuleFileNameW(NULL, exe, 32768);
    if (!n || n > 32700 || !clean_environment()) return 110;
    wcscpy(home, exe);
    wchar_t *sep = wcsrchr(home, L'\\');
    if (!sep) return 110;
    wcscpy(sep, L"\\_internal");
    DWORD flags = LOAD_LIBRARY_SEARCH_SYSTEM32 | LOAD_LIBRARY_SEARCH_USER_DIRS;
    if (!SetDefaultDllDirectories(flags) || !AddDllDirectory(home)) return 110;
    swprintf(full, 32768, L"%ls\\python314.dll", home);
    // Never use legacy registrations when a machine policy exists or is inaccessible.
    DWORD bytes = 0;
    LSTATUS policy = RegGetValueW(HKEY_LOCAL_MACHINE, L"SOFTWARE\\App-Verbund\\SharedSetup\\v3",
        L"PythonApproval", RRF_RT_ANY | RRF_NOEXPAND | RRF_SUBKEY_WOW6464KEY,
        NULL, NULL, &bytes);
    HMODULE dll = NULL;
    if (policy == ERROR_FILE_NOT_FOUND || policy == ERROR_PATH_NOT_FOUND) {
        dll = registered_runtime(HKEY_LOCAL_MACHINE);
        if (!dll) dll = registered_runtime(HKEY_CURRENT_USER);
    }
    if (!dll) dll = verified_python(full);
    if (!dll) { fputs("Verified CPython 3.14.11 x64 unavailable. Repair Mining Fleet.\n", stderr); return 111; }
    BIND(Config *, PyInitConfig_Create, (void));
    BIND(void, PyInitConfig_Free, (Config *));
    BIND(int, PyInitConfig_SetInt, (Config *, const char *, int64_t));
    BIND(int, PyInitConfig_SetStr, (Config *, const char *, const char *));
    BIND(int, PyInitConfig_SetStrList, (Config *, const char *, size_t, char *const *));
    BIND(int, Py_InitializeFromInitConfig, (Config *));
    BIND(int, PyInitConfig_GetError, (Config *, const char **));
    BIND(int, Py_RunMain, (void));
    Config *cfg = PyInitConfig_Create();
    char **args = calloc(argc, sizeof(*args));
    if (!cfg || !args) return 112;
    for (int i = 0; i < argc; i++) args[i] = utf8(i ? argv[i] : exe);
    swprintf(full, 32768, L"%ls\\base_library.zip", home);
    char *paths[3] = {utf8(full), NULL, utf8(home)};
    swprintf(full, 32768, L"%ls\\stdlib.zip", home);
    paths[1] = utf8(full);
#define SET(call) if ((call) < 0) goto error
    SET(PyInitConfig_SetInt(cfg, "isolated", 0));
    SET(PyInitConfig_SetInt(cfg, "use_environment", 1));
    SET(PyInitConfig_SetInt(cfg, "safe_path", 1));
    SET(PyInitConfig_SetInt(cfg, "parse_argv", 0));
    SET(PyInitConfig_SetInt(cfg, "site_import", 0));
    SET(PyInitConfig_SetInt(cfg, "user_site_directory", 0));
    SET(PyInitConfig_SetInt(cfg, "write_bytecode", 0));
    SET(PyInitConfig_SetInt(cfg, "utf8_mode", 1));
    SET(PyInitConfig_SetStr(cfg, "home", paths[2]));
    SET(PyInitConfig_SetStr(cfg, "executable", args[0]));
    SET(PyInitConfig_SetStr(cfg, "program_name", args[0]));
    SET(PyInitConfig_SetStrList(cfg, "module_search_paths", 3, paths));
    SET(PyInitConfig_SetStrList(cfg, "argv", argc, args));
    SET(PyInitConfig_SetStr(cfg, "run_command",
        "import sys,os;sys.frozen=True;import runtime314;"
        "runtime314.require_target(strict_jit=os.getenv('MINING_FLEET_JIT')!='0');"
        "import desktop;desktop.main()\n"));
    SET(Py_InitializeFromInitConfig(cfg));
    PyInitConfig_Free(cfg);
    for (int i = 0; i < argc; ++i) free(args[i]);
    free(args);
    for (int i = 0; i < 3; ++i) free(paths[i]);
    return Py_RunMain();
error:
    {
        const char *err = NULL;
        PyInitConfig_GetError(cfg, &err);
        fprintf(stderr, "CPython initialization: %s\n", err ? err : "failed");
        PyInitConfig_Free(cfg);
        return 113;
    }
}
