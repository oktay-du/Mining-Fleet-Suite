[CmdletBinding(SupportsShouldProcess)]
param([switch]$SystemPagefile, [switch]$GrantLargePages, [switch]$PowerOptions)
$ErrorActionPreference = 'Stop'
$computer = Get-CimInstance Win32_ComputerSystem
$identity = [Security.Principal.WindowsIdentity]::GetCurrent()
$admin = [Security.Principal.WindowsPrincipal]::new($identity).IsInRole([Security.Principal.WindowsBuiltInRole]::Administrator)
[PSCustomObject]@{
    Account = $identity.Name
    Admin = $admin
    SystemManagedPagefile = $computer.AutomaticManagedPagefile
    LockPagesPrivilegePresent = [bool](whoami.exe /priv | Select-String 'SeLockMemoryPrivilege')
    LogicalProcessors = $computer.NumberOfLogicalProcessors
    MemoryGiB = [math]::Round($computer.TotalPhysicalMemory / 1GB, 1)
} | Format-List
Get-CimInstance Win32_PageFileUsage | Format-Table Name, AllocatedBaseSize, CurrentUsage, PeakUsage
Get-CimInstance Win32_VideoController | Format-Table Name, DriverVersion
Get-CimInstance Win32_SystemDriver | Where-Object Name -Match 'WinRing0' | Format-Table Name, State, StartMode
powercfg.exe /getactivescheme
if ($PowerOptions) { Start-Process -FilePath 'powercfg.cpl' }
if (($SystemPagefile -or $GrantLargePages) -and !$admin -and !$WhatIfPreference) {
    throw 'Run as administrator with the intended mining account.'
}
if ($SystemPagefile -and $PSCmdlet.ShouldProcess($env:COMPUTERNAME,'Let Windows manage the pagefile')) {
    Set-CimInstance -InputObject $computer -Property @{ AutomaticManagedPagefile = $true }
}
if ($GrantLargePages -and $PSCmdlet.ShouldProcess($identity.Name,'Grant Lock pages in memory to this account')) {
    Add-Type -TypeDefinition @"
using System;
using System.Runtime.InteropServices;
using System.ComponentModel;
public static class LargePagesPolicy {
    [StructLayout(LayoutKind.Sequential)] struct Attributes {
        public int Length;
        public IntPtr Root, Name;
        public uint Flags;
        public IntPtr Descriptor, Quality;
    }
    [StructLayout(LayoutKind.Sequential)] struct Name {
        public ushort Length, Capacity;
        public IntPtr Text;
    }
    [DllImport("advapi32.dll")] static extern uint LsaOpenPolicy(IntPtr system, ref Attributes attr, uint access, out IntPtr handle);
    [DllImport("advapi32.dll")] static extern uint LsaAddAccountRights(IntPtr policy, byte[] sid, ref Name rights, uint count);
    [DllImport("advapi32.dll")] static extern uint LsaClose(IntPtr handle);
    [DllImport("advapi32.dll")] static extern int LsaNtStatusToWinError(uint status);
    static void Check(uint status) {
        if (status != 0) throw new Win32Exception(LsaNtStatusToWinError(status));
    }
    public static void Grant(byte[] sid) {
        var a = new Attributes();
        a.Length = Marshal.SizeOf(a);
        IntPtr handle;
        Check(LsaOpenPolicy(IntPtr.Zero, ref a, 0x810, out handle));
        var name = new Name();
        try {
            string right = "SeLockMemoryPrivilege";
            name.Text = Marshal.StringToHGlobalUni(right);
            name.Length = (ushort)(right.Length * 2);
            name.Capacity = (ushort)(name.Length + 2);
            Check(LsaAddAccountRights(handle, sid, ref name, 1));
        } finally {
            Marshal.FreeHGlobal(name.Text);
            LsaClose(handle);
        }
    }
}
"@
    $bytes = New-Object byte[] $identity.User.BinaryLength
    $identity.User.GetBinaryForm($bytes, 0)
    [LargePagesPolicy]::Grant($bytes)
    Write-Output 'Sign out and sign back in. Check actual allocation in the XMRig log.'
}
