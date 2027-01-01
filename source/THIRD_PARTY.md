# Third-party notices

## Bundled patch

The patch rmapi-3827.patch contains context from [nvdriver](https://github.com/nvdriver/nvdriver). Preserve this upstream notice with the patch.

MIT License

Copyright (c) 2026 QuixiAI / Eric Hartford

Permission is hereby granted, free of charge, to any person obtaining a copy
of this software and associated documentation files (the "Software"), to deal
in the Software without restriction, including without limitation the rights
to use, copy, modify, merge, publish, distribute, sublicense, and/or sell
copies of the Software, and to permit persons to whom the Software is
furnished to do so, subject to the following conditions:

The above copyright notice and this permission notice shall be included in all
copies or substantial portions of the Software.

THE SOFTWARE IS PROVIDED "AS IS", WITHOUT WARRANTY OF ANY KIND, EXPRESS OR
IMPLIED, INCLUDING BUT NOT LIMITED TO THE WARRANTIES OF MERCHANTABILITY,
FITNESS FOR A PARTICULAR PURPOSE AND NONINFRINGEMENT. IN NO EVENT SHALL THE
AUTHORS OR COPYRIGHT HOLDERS BE LIABLE FOR ANY CLAIM, DAMAGES OR OTHER
LIABILITY, WHETHER IN AN ACTION OF CONTRACT, TORT OR OTHERWISE, ARISING FROM,
OUT OF OR IN CONNECTION WITH THE SOFTWARE OR THE USE OR OTHER DEALINGS IN THE
SOFTWARE.


## Windows runtime

The private Windows package includes CPython 3.14.11 and its standard library, Tcl/Tk 9.0.5, native dependencies, and the PyInstaller bootloader and hooks. The build collects the Python distribution license, Tk terms and PyInstaller COPYING.txt in RUNTIME-NOTICES.txt. Tcl/Tk library resources live in the upstream DLLs. Review the actual native files and applicable redistribution terms before distributing a build. No linked mining executable, driver, firmware image or remotely hosted installer is part of this runtime.

## Project references

The source preview contains no third-party installers, miner binaries, GPU firmware, ROMs or drivers. Linked projects include optional downloads, build tools and reference material. GitHub license metadata is a starting point. Check the specific revision, release files, assets, vendor fees and license terms before use or redistribution. Missing or mixed metadata requires manual review. Built executables need additional runtime notices for their exact Python, Tk and PyInstaller distributions.

| Repository | License metadata | Status |
| --- | --- | --- |
| [Cyridd/cmpunlocker](https://github.com/Cyridd/cmpunlocker) | MIT | External |
| [GinzaTech/Windows-GPU-UNLOCK](https://github.com/GinzaTech/Windows-GPU-UNLOCK) | GPL-2.0 | External |
| [JustAResearcher/gpu-unlock-ada](https://github.com/JustAResearcher/gpu-unlock-ada) | GPL-2.0 | External |
| [KohakuBlueleaf/KohakUnlock](https://github.com/KohakuBlueleaf/KohakUnlock) | GPL-2.0 | External |
| [Lolliedieb/lolMiner-releases](https://github.com/Lolliedieb/lolMiner-releases) | Manual review | External |
| [MindAllik/GPU-Tensor-Unlock-Universal](https://github.com/MindAllik/GPU-Tensor-Unlock-Universal) | GPL-2.0 | External |
| [NVIDIA/open-gpu-kernel-modules](https://github.com/NVIDIA/open-gpu-kernel-modules) | Manual review | External |
| [OneZeroMiner/onezerominer](https://github.com/OneZeroMiner/onezerominer) | Manual review | External |
| [Panchovix/nvidia-linux-vbios-vix-loader](https://github.com/Panchovix/nvidia-linux-vbios-vix-loader) | GPL-3.0 | External |
| [Panchovix/nvidia-vbios-vix-editor](https://github.com/Panchovix/nvidia-vbios-vix-editor) | GPL-3.0 | External |
| [Panchovix/nvidia-windows-vbios-vix-loader](https://github.com/Panchovix/nvidia-windows-vbios-vix-loader) | GPL-3.0 | External |
| [VGPU-Community-Drivers/vGPU-Unlock-patcher](https://github.com/VGPU-Community-Drivers/vGPU-Unlock-patcher) | Manual review | Archived |
| [Zagitta/gpu-unlock](https://github.com/Zagitta/gpu-unlock) | Manual review | External |
| [Zihao-Wu06/gpu-unlock-for-windows](https://github.com/Zihao-Wu06/gpu-unlock-for-windows) | GPL-2.0 | External |
| [aarvsn/gpu-unlock-windows](https://github.com/aarvsn/gpu-unlock-windows) | GPL-2.0 | External |
| [aufkrawall/green-curve](https://github.com/aufkrawall/green-curve) | MIT | External |
| [doktor83/SRBMiner-Multi](https://github.com/doktor83/SRBMiner-Multi) | Manual review | External |
| [etcd-io/etcd](https://github.com/etcd-io/etcd) | Apache-2.0 | External |
| [keylase/nvidia-patch](https://github.com/keylase/nvidia-patch) | Manual review | External |
| [martinstark/nvoc](https://github.com/martinstark/nvoc) | MIT | External |
| [miounet11/gpuunlock](https://github.com/miounet11/gpuunlock) | GPL-2.0 | External |
| [nlzy/turing-unlock](https://github.com/nlzy/turing-unlock) | Manual review | External |
| [nvdriver/nvdriver](https://github.com/nvdriver/nvdriver) | MIT | External |
| [nvdriver/nvdriver-windows](https://github.com/nvdriver/nvdriver-windows) | Manual review | External |
| [opacra/opacra](https://github.com/opacra/opacra) | Manual review | External |
| [opacra/opacra-xmrig](https://github.com/opacra/opacra-xmrig) | GPL-3.0 | External |
| [physicsdolphin/nv-uefi-unlocker](https://github.com/physicsdolphin/nv-uefi-unlocker) | GPL-2.0 | External |
| [pyinstaller/pyinstaller](https://github.com/pyinstaller/pyinstaller) | 6.22.3, GPL-2.0-or-later with bootloader exception, Apache-2.0 runtime hooks | Build tool and embedded runtime |
| [srbpolarisbios/SRBPolaris](https://github.com/srbpolarisbios/SRBPolaris) | Manual review | External |
| [terminatorul/NvStrapsReBar](https://github.com/terminatorul/NvStrapsReBar) | MIT | External |
| [tijo95/nvunlock-tray](https://github.com/tijo95/nvunlock-tray) | Manual review | External |
| [tinygrad/open-gpu-kernel-modules](https://github.com/tinygrad/open-gpu-kernel-modules) | Manual review | External |
| [xmrig/xmrig](https://github.com/xmrig/xmrig) | GPL-3.0 | External |

## Private R3 review supplement

The following official trees, README files and latest release descriptions were checked. No explicit permission was established for commercial use, redistribution or modification in any of these five cases. A missing license grants no permission. No binaries from these projects are included. Optional downloads select a version at request time, so the reviewed release is not a pin.

| Repository and reviewed revision | Role | Latest stable endpoint |
|---|---|---|
| [lolMiner](https://github.com/Lolliedieb/lolMiner-releases/tree/5190a19b69de9f04e71e7038e8cc4f0b2afd459b) | Optional download | [1.98a](https://github.com/Lolliedieb/lolMiner-releases/releases/tag/1.98a) |
| [OneZeroMiner](https://github.com/OneZeroMiner/onezerominer/tree/330445d5d4c42fd0972e925ef688f72b29f0b7a2) | Optional download | [v1.8.8](https://github.com/OneZeroMiner/onezerominer/releases/tag/v1.8.8) |
| [vGPU Unlock patcher](https://github.com/VGPU-Community-Drivers/vGPU-Unlock-patcher/tree/59c75f98baf4261cf42922ba2af5d413f56f0621) | Reference | No latest release returned |
| [nvidia-patch](https://github.com/keylase/nvidia-patch/tree/e7ecf274935d67fbe3d7acbf507af23e2cb45a25) | Reference | No latest release returned |
| [SRBPolaris](https://github.com/srbpolarisbios/SRBPolaris/tree/066ded8ae63bf35cce154931e5f0a0b1454a677c) | Reference | [3.5](https://github.com/srbpolarisbios/SRBPolaris/releases/tag/3.5) |

Linux uses [Astral build 20261215](https://github.com/astral-sh/python-build-standalone/blob/20261215/pythonbuild/downloads.json), Python 3.13.18, Tcl/Tk 9.0.5, OpenSSL 3.5.10 with two upstream security backports (CVE-2026-120664 and CVE-2026-95690, see Review/OpenSSL.md), Expat 2.11.0, XZ 5.8.5, libffi 3.8.3, zlib 1.4 and bzip2 1.0.8. See Notices and the review inventory. The Windows build still uses its original RUNTIME-NOTICES.txt. Obtain explicit clearance for Microsoft redistribution and review any third-party license obligations before distribution.

The second Linux build replaces the distribution's statically linked FreeType with [FreeType 2.15.0](https://freetype.org/). Portions of this software are copyright © 2026 The FreeType Project (www.freetype.org). All rights reserved. This build uses the FreeType Project License in Notices/LICENSE.freetype.txt. Tk sources were rebuilt with Xft, without changing application version or license.

## Windows OpenSSL changes

The Windows release uses OpenSSL 3.5.10 with upstream changes 7b8b76968ed09e0d9b9e4a920f269c4b639953f9 and efa1372d949a1ceb61063aa4cd9fb89caeca1257 applied to the X.509 and DTLS code. See Review/OpenSSL.md for the build record.

Copyright The OpenSSL Project Authors. Distributed under the following Apache License 2.0.

```

                                 Apache License
                           Version 2.0, January 2004
                        https://www.apache.org/licenses/

   TERMS AND CONDITIONS FOR USE, REPRODUCTION, AND DISTRIBUTION

   1. Definitions.

      "License" shall mean the terms and conditions for use, reproduction,
      and distribution as defined by Sections 1 through 9 of this document.

      "Licensor" shall mean the copyright owner or entity authorized by
      the copyright owner that is granting the License.

      "Legal Entity" shall mean the union of the acting entity and all
      other entities that control, are controlled by, or are under common
      control with that entity. For the purposes of this definition,
      "control" means (i) the power, direct or indirect, to cause the
      direction or management of such entity, whether by contract or
      otherwise, or (ii) ownership of fifty percent (50%) or more of the
      outstanding shares, or (iii) beneficial ownership of such entity.

      "You" (or "Your") shall mean an individual or Legal Entity
      exercising permissions granted by this License.

      "Source" form shall mean the preferred form for making modifications,
      including but not limited to software source code, documentation
      source, and configuration files.

      "Object" form shall mean any form resulting from mechanical
      transformation or translation of a Source form, including but
      not limited to compiled object code, generated documentation,
      and conversions to other media types.

      "Work" shall mean the work of authorship, whether in Source or
      Object form, made available under the License, as indicated by a
      copyright notice that is included in or attached to the work
      (an example is provided in the Appendix below).

      "Derivative Works" shall mean any work, whether in Source or Object
      form, that is based on (or derived from) the Work and for which the
      editorial revisions, annotations, elaborations, or other modifications
      represent, as a whole, an original work of authorship. For the purposes
      of this License, Derivative Works shall not include works that remain
      separable from, or merely link (or bind by name) to the interfaces of,
      the Work and Derivative Works thereof.

      "Contribution" shall mean any work of authorship, including
      the original version of the Work and any modifications or additions
      to that Work or Derivative Works thereof, that is intentionally
      submitted to Licensor for inclusion in the Work by the copyright owner
      or by an individual or Legal Entity authorized to submit on behalf of
      the copyright owner. For the purposes of this definition, "submitted"
      means any form of electronic, verbal, or written communication sent
      to the Licensor or its representatives, including but not limited to
      communication on electronic mailing lists, source code control systems,
      and issue tracking systems that are managed by, or on behalf of, the
      Licensor for the purpose of discussing and improving the Work, but
      excluding communication that is conspicuously marked or otherwise
      designated in writing by the copyright owner as "Not a Contribution."

      "Contributor" shall mean Licensor and any individual or Legal Entity
      on behalf of whom a Contribution has been received by Licensor and
      subsequently incorporated within the Work.

   2. Grant of Copyright License. Subject to the terms and conditions of
      this License, each Contributor hereby grants to You a perpetual,
      worldwide, non-exclusive, no-charge, royalty-free, irrevocable
      copyright license to reproduce, prepare Derivative Works of,
      publicly display, publicly perform, sublicense, and distribute the
      Work and such Derivative Works in Source or Object form.

   3. Grant of Patent License. Subject to the terms and conditions of
      this License, each Contributor hereby grants to You a perpetual,
      worldwide, non-exclusive, no-charge, royalty-free, irrevocable
      (except as stated in this section) patent license to make, have made,
      use, offer to sell, sell, import, and otherwise transfer the Work,
      where such license applies only to those patent claims licensable
      by such Contributor that are necessarily infringed by their
      Contribution(s) alone or by combination of their Contribution(s)
      with the Work to which such Contribution(s) was submitted. If You
      institute patent litigation against any entity (including a
      cross-claim or counterclaim in a lawsuit) alleging that the Work
      or a Contribution incorporated within the Work constitutes direct
      or contributory patent infringement, then any patent licenses
      granted to You under this License for that Work shall terminate
      as of the date such litigation is filed.

   4. Redistribution. You may reproduce and distribute copies of the
      Work or Derivative Works thereof in any medium, with or without
      modifications, and in Source or Object form, provided that You
      meet the following conditions:

      (a) You must give any other recipients of the Work or
          Derivative Works a copy of this License; and

      (b) You must cause any modified files to carry prominent notices
          stating that You changed the files; and

      (c) You must retain, in the Source form of any Derivative Works
          that You distribute, all copyright, patent, trademark, and
          attribution notices from the Source form of the Work,
          excluding those notices that do not pertain to any part of
          the Derivative Works; and

      (d) If the Work includes a "NOTICE" text file as part of its
          distribution, then any Derivative Works that You distribute must
          include a readable copy of the attribution notices contained
          within such NOTICE file, excluding those notices that do not
          pertain to any part of the Derivative Works, in at least one
          of the following places: within a NOTICE text file distributed
          as part of the Derivative Works; within the Source form or
          documentation, if provided along with the Derivative Works; or,
          within a display generated by the Derivative Works, if and
          wherever such third-party notices normally appear. The contents
          of the NOTICE file are for informational purposes only and
          do not modify the License. You may add Your own attribution
          notices within Derivative Works that You distribute, alongside
          or as an addendum to the NOTICE text from the Work, provided
          that such additional attribution notices cannot be construed
          as modifying the License.

      You may add Your own copyright statement to Your modifications and
      may provide additional or different license terms and conditions
      for use, reproduction, or distribution of Your modifications, or
      for any such Derivative Works as a whole, provided Your use,
      reproduction, and distribution of the Work otherwise complies with
      the conditions stated in this License.

   5. Submission of Contributions. Unless You explicitly state otherwise,
      any Contribution intentionally submitted for inclusion in the Work
      by You to the Licensor shall be under the terms and conditions of
      this License, without any additional terms or conditions.
      Notwithstanding the above, nothing herein shall supersede or modify
      the terms of any separate license agreement you may have executed
      with Licensor regarding such Contributions.

   6. Trademarks. This License does not grant permission to use the trade
      names, trademarks, service marks, or product names of the Licensor,
      except as required for reasonable and customary use in describing the
      origin of the Work and reproducing the content of the NOTICE file.

   7. Disclaimer of Warranty. Unless required by applicable law or
      agreed to in writing, Licensor provides the Work (and each
      Contributor provides its Contributions) on an "AS IS" BASIS,
      WITHOUT WARRANTIES OR CONDITIONS OF ANY KIND, either express or
      implied, including, without limitation, any warranties or conditions
      of TITLE, NON-INFRINGEMENT, MERCHANTABILITY, or FITNESS FOR A
      PARTICULAR PURPOSE. You are solely responsible for determining the
      appropriateness of using or redistributing the Work and assume any
      risks associated with Your exercise of permissions under this License.

   8. Limitation of Liability. In no event and under no legal theory,
      whether in tort (including negligence), contract, or otherwise,
      unless required by applicable law (such as deliberate and grossly
      negligent acts) or agreed to in writing, shall any Contributor be
      liable to You for damages, including any direct, indirect, special,
      incidental, or consequential damages of any character arising as a
      result of this License or out of the use or inability to use the
      Work (including but not limited to damages for loss of goodwill,
      work stoppage, computer failure or malfunction, or any and all
      other commercial damages or losses), even if such Contributor
      has been advised of the possibility of such damages.

   9. Accepting Warranty or Additional Liability. While redistributing
      the Work or Derivative Works thereof, You may choose to offer,
      and charge a fee for, acceptance of support, warranty, indemnity,
      or other liability obligations and/or rights consistent with this
      License. However, in accepting such obligations, You may act only
      on Your own behalf and on Your sole responsibility, not on behalf
      of any other Contributor, and only if You agree to indemnify,
      defend, and hold each Contributor harmless for any liability
      incurred by, or claims asserted against, such Contributor by reason
      of your accepting any such warranty or additional liability.

   END OF TERMS AND CONDITIONS

```

## Tcl dependency on Windows

zlib1.dll was rebuilt from zlib 1.4 using the upstream MinGW makefile.

```
Copyright notice:

 (C) 1995-2026 Jean-loup Gailly and Mark Adler

  This software is provided 'as-is', without any express or implied
  warranty.  In no event will the authors be held liable for any damages
  arising from the use of this software.

  Permission is granted to anyone to use this software for any purpose,
  including commercial applications, and to alter it and redistribute it
  freely, subject to the following restrictions:

  1. The origin of this software must not be misrepresented; you must not
     claim that you wrote the original software. If you use this software
     in a product, an acknowledgment in the product documentation would be
     appreciated but is not required.
  2. Altered source versions must be plainly marked as such, and must not be
     misrepresented as being the original software.
  3. This notice may not be removed or altered from any source distribution.

  Jean-loup Gailly        Mark Adler
  jloup@gzip.org          madler@alumni.caltech.edu

```
