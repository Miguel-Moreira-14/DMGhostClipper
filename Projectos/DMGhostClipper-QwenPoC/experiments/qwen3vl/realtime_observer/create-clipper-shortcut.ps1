$ErrorActionPreference='Stop'
$exe=Join-Path $PSScriptRoot 'DMGhostPT Clipper.exe'
$icon=Join-Path $PSScriptRoot 'assets\DMGhostPT.ico'
$desktop=[Environment]::GetFolderPath('Desktop')
$link=Join-Path $desktop 'DMGhostPT Clipper.lnk'
$compiler=Join-Path $env:WINDIR 'Microsoft.NET\Framework64\v4.0.30319\csc.exe'
& $compiler /nologo /target:winexe "/out:$exe" "/win32icon:$icon" /reference:System.Windows.Forms.dll (Join-Path $PSScriptRoot 'ClipperLauncher.cs')
if ($LASTEXITCODE) {throw 'Erro ao criar o lançador'}
$shortcut=(New-Object -ComObject WScript.Shell).CreateShortcut($link)
if ($shortcut.TargetPath -and $shortcut.TargetPath -ne $exe) {throw 'Já existe um atalho diferente com este nome.'}
$shortcut.TargetPath=$exe
$shortcut.WorkingDirectory=$PSScriptRoot
$shortcut.IconLocation="$exe,0"
$shortcut.Description='DMGhostPT Clipper — Observer e Editor de vídeo'
$shortcut.Save()
if (-not ('ClipperPin' -as [type])) {
Add-Type -TypeDefinition @"
using System;
using System.Runtime.InteropServices;
public static class ClipperPin {
    [ComImport, Guid("886d8eeb-8cf2-4446-8d02-cdba1dbdcf99"), InterfaceType(ComInterfaceType.InterfaceIsIUnknown)]
    interface Store {
        void Count(out uint count);
        void At(uint index, out Key key);
        void Get(ref Key key, out Value value);
        void Set(ref Key key, ref Value value);
        void Commit();
    }
    [StructLayout(LayoutKind.Sequential, Pack=4)] struct Key { public Guid fmt; public uint id; }
    [StructLayout(LayoutKind.Explicit, Size=24)] struct Value {
        [FieldOffset(0)] public ushort type;
        [FieldOffset(8)] public IntPtr ptr;
    }
    [DllImport("shell32.dll",CharSet=CharSet.Unicode,PreserveSig=false)]
    static extern void SHGetPropertyStoreFromParsingName(string name, IntPtr ctx, uint flags,ref Guid iid, out Store store);
    public static void SetID(string path,string id) {
        Store store;
        Guid iid=typeof(Store).GUID;
        SHGetPropertyStoreFromParsingName(path,IntPtr.Zero,2,ref iid,out store);
        Key key=new Key { fmt=new Guid("9F4C2855-9F79-4B39-A8D0-E1D42DE1D5F3"),id=5 };
        Value value=new Value {type=31,ptr=Marshal.StringToCoTaskMemUni(id)};
        try {store.Set(ref key,ref value);store.Commit();}
        finally { Marshal.FreeCoTaskMem(value.ptr); Marshal.ReleaseComObject(store); }
    }
}
"@
}
[ClipperPin]::SetID($link,'DMGhostPT.Clipper.Desktop')
$folder=(New-Object -ComObject Shell.Application).Namespace($desktop)
$folder.ParseName('DMGhostPT Clipper.lnk').ExtendedProperty('System.AppUserModel.ID')
$shortcut.TargetPath
