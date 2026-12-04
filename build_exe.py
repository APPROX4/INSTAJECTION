"""
===============================================================================
 INSTAJECTION — Advanced Executable (EXE) Builder & Packager
 Supports PyInstaller Standalone EXE & BeeWare Briefcase Integration
===============================================================================
Usage:
    python build_exe.py                   (Builds single-file EXE via PyInstaller)
    python build_exe.py --briefcase       (Generates pyproject.toml & builds via BeeWare Briefcase)
    python build_exe.py --onedir          (Builds directory distribution)
    python build_exe.py --console         (Builds EXE with console window for debugging)
    python build_exe.py --clean           (Cleans build artifacts and dist folder)
===============================================================================
"""

import sys
import os
import shutil
import subprocess
import argparse
from pathlib import Path
from PIL import Image

# Fix Windows console encoding for Unicode/Emojis
if sys.platform == "win32":
    try:
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
        sys.stderr.reconfigure(encoding="utf-8", errors="replace")
    except Exception:
        pass

# Build Constants
APP_NAME = "Instajection"
APP_DISPLAY_NAME = "INSTAJECTION"
AUTHOR = "APPROX"
VERSION = "2.0.2"
VERSION_TUPLE = (2, 0, 2, 0)
GITHUB_URL = "https://github.com/APPROX4/Instagram-Profile-Downloader-Script"
MAIN_SCRIPT = "main.py"

BASE_DIR = Path(__file__).parent.resolve()
LOGO_DIR = BASE_DIR / "logo"
PNG_LOGO = LOGO_DIR / "instajection-icon.png"
ICO_LOGO = LOGO_DIR / "icon.ico"
DIST_DIR = BASE_DIR / "dist"
BUILD_DIR = BASE_DIR / "build"
VERSION_FILE = BASE_DIR / "file_version_info.txt"
PYPROJECT_FILE = BASE_DIR / "pyproject.toml"


def print_banner(text: str):
    line = "═" * 70
    print(f"\n{line}\n  {text}\n{line}")


def ensure_icon() -> Path:
    """Generate high-quality multi-resolution icon.ico from official PNG logo."""
    needs_build = not ICO_LOGO.exists()
    if not needs_build and PNG_LOGO.exists():
        try:
            if PNG_LOGO.stat().st_mtime > ICO_LOGO.stat().st_mtime:
                needs_build = True
            else:
                with Image.open(ICO_LOGO) as existing_ico:
                    ico_sizes = getattr(existing_ico, "ico", None)
                    sizes_present = ico_sizes.sizes() if ico_sizes else set()
                    if (256, 256) not in sizes_present:
                        needs_build = True
        except Exception:
            needs_build = True

    if needs_build and PNG_LOGO.exists():
        print("🎨 Generating multi-resolution icon.ico from official logo PNG…")
        try:
            with Image.open(PNG_LOGO) as raw_img:
                img = raw_img.convert("RGBA")
                if max(img.size) < 256:
                    # Preserve pure border colour across transparent pixels to prevent resize halos
                    px = list(img.getdata())
                    opaque = [(r, g, b) for (r, g, b, a) in px if a > 200]
                    if opaque:
                        avg_rgb = tuple(sum(c[i] for c in opaque) // len(opaque) for i in range(3))
                        # For single-hue icons, keep uniform RGB so alpha carries clean anti-aliasing
                        if max(max(c[i] for c in opaque) - min(c[i] for c in opaque) for i in range(3)) <= 12:
                            clean = Image.new("RGBA", img.size)
                            clean.putdata([(avg_rgb[0], avg_rgb[1], avg_rgb[2], a) for (_, _, _, a) in px])
                            img = clean
                    img = img.resize((256, 256), Image.Resampling.BILINEAR)
                sizes = [(256, 256), (128, 128), (64, 64), (48, 48), (32, 32), (16, 16)]
                img.save(ICO_LOGO, format="ICO", sizes=sizes)
            print(f"✅ Created multi-resolution icon: {ICO_LOGO}")
        except Exception as exc:
            print(f"⚠️  Could not create icon.ico: {exc}")
    return ICO_LOGO if ICO_LOGO.exists() else PNG_LOGO


def find_customtkinter_path() -> str:
    """Locate CustomTkinter installation directory to bundle themes/assets."""
    try:
        import customtkinter
        ctk_path = Path(customtkinter.__file__).parent.resolve()
        print(f"📦 CustomTkinter assets located at: {ctk_path}")
        return str(ctk_path)
    except ImportError:
        print("❌ CustomTkinter is not installed. Please run: pip install -r requirements.txt")
        sys.exit(1)


def generate_version_info():
    """Create Windows Version Info definition file for PyInstaller."""
    version_content = f"""# UTF-8
# VSVersionInfo specification file
VSVersionInfo(
  ffi=FixedFileInfo(
    filevers={VERSION_TUPLE},
    prodvers={VERSION_TUPLE},
    mask=0x3f,
    flags=0x0,
    OS=0x40004,
    fileType=0x1,
    subtype=0x0,
    date=(0, 0)
  ),
  kids=[
    StringFileInfo(
      [
        StringTable(
          '040904B0',
          [
            StringStruct('CompanyName', '{AUTHOR}'),
            StringStruct('FileDescription', '{APP_DISPLAY_NAME} — Instagram Images, Reels & Highlights Downloader'),
            StringStruct('FileVersion', '{VERSION}'),
            StringStruct('InternalName', '{APP_NAME}'),
            StringStruct('LegalCopyright', 'Copyright (c) 2026 {AUTHOR}. GPL-3.0 License.'),
            StringStruct('OriginalFilename', '{APP_NAME}.exe'),
            StringStruct('ProductName', '{APP_DISPLAY_NAME}'),
            StringStruct('ProductVersion', '{VERSION}'),
            StringStruct('Comments', 'Instagram profile media downloader powered by Selenium & CustomTkinter')
          ]
        )
      ]
    ),
    VarFileInfo([VarStruct('Translation', [1033, 1200])])
  ]
)
"""
    VERSION_FILE.write_text(version_content, encoding="utf-8")
    print(f"📄 Version info generated: {VERSION_FILE.name}")


def ensure_license_rtf():
    """Generate LICENSE.rtf for WiX MSI installer dialog compatibility."""
    txt_license = BASE_DIR / "LICENSE"
    rtf_license = BASE_DIR / "LICENSE.rtf"
    if txt_license.exists():
        try:
            content = txt_license.read_text(encoding="utf-8", errors="replace")
            rtf_lines = [line.replace("\\", "\\\\").replace("{", "\\{").replace("}", "\\}") for line in content.splitlines()]
            rtf_body = "\\par\n".join(rtf_lines)
            rtf_content = r"{\rtf1\ansi\deff0{\fonttbl{\f0 Arial;}}\f0\fs18 " + rtf_body + r"}"
            rtf_license.write_text(rtf_content, encoding="utf-8")
            print(f"📄 License RTF generated: {rtf_license.name}")
        except Exception as exc:
            print(f"⚠️  Could not generate LICENSE.rtf: {exc}")


def generate_briefcase_pyproject():
    """Generate pyproject.toml and instajection package for BeeWare Briefcase builds."""
    ensure_license_rtf()
    pkg_dir = BASE_DIR / "instajection"
    pkg_dir.mkdir(exist_ok=True)
    
    init_file = pkg_dir / "__init__.py"
    if not init_file.exists():
        init_file.write_text('"""INSTAJECTION package."""\n', encoding="utf-8")
        
    main_file = pkg_dir / "__main__.py"
    main_content = """import sys
import os

# Root directory of the app
root_dir = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if root_dir not in sys.path:
    sys.path.insert(0, root_dir)

# Add DLL search directories for _tkinter, tcl86t.dll, tk86t.dll
dll_dirs = [
    root_dir,
    os.path.join(root_dir, "python"),
    os.path.join(root_dir, "app_packages"),
]
for d in dll_dirs:
    if os.path.isdir(d):
        if hasattr(os, "add_dll_directory"):
            try:
                os.add_dll_directory(d)
            except Exception:
                pass
        if d not in sys.path:
            sys.path.insert(0, d)

# Set TCL_LIBRARY and TK_LIBRARY environment variables
for base in [root_dir, os.path.join(root_dir, "python"), os.path.join(root_dir, "app_packages")]:
    tcl_path = os.path.join(base, "tcl")
    if os.path.isdir(tcl_path):
        tcl_lib = os.path.join(tcl_path, "tcl8.6")
        tk_lib = os.path.join(tcl_path, "tk8.6")
        if os.path.isdir(tcl_lib):
            os.environ["TCL_LIBRARY"] = tcl_lib
        if os.path.isdir(tk_lib):
            os.environ["TK_LIBRARY"] = tk_lib
        break

from main import main

if __name__ == "__main__":
    main()
"""
    main_file.write_text(main_content, encoding="utf-8")
    print(f"📦 Briefcase package initialized: {pkg_dir.name}/")

    pyproject_content = f"""[tool.briefcase]
project_name = "{APP_DISPLAY_NAME}"
bundle = "com.approx"
version = "{VERSION}"
url = "{GITHUB_URL}"
author = "{AUTHOR}"
author_email = "approx415@gmail.com"
license = "GPL-3.0"
license-files = ["LICENSE.rtf"]

[tool.briefcase.app.{APP_NAME.lower()}]
formal_name = "{APP_DISPLAY_NAME}"
description = "Instagram Profile Downloader — Images, Reels and Highlights"
long_description = "Downloads images, reels, and story highlights from public Instagram profiles."
icon = "logo/icon"
sources = [
    "instajection",
    "main.py",
    "ui_app.py",
    "config.py",
    "downloader.py",
    "instagram_bot.py",
]
resources = [
    "logo",
]
requires = [
    "customtkinter>=5.2.0",
    "selenium>=4.15.0",
    "webdriver-manager>=4.0.0",
    "Pillow>=10.0.0",
    "requests>=2.31.0",
    "cryptography>=41.0.0",
]

[tool.briefcase.app.{APP_NAME.lower()}.windows]
requires = []
"""
    PYPROJECT_FILE.write_text(pyproject_content, encoding="utf-8")
    print(f"🐝 BeeWare Briefcase config generated: {PYPROJECT_FILE.name}")


def clean_build_dirs():
    """Remove temporary build directories and spec files."""
    print("🧹 Cleaning temporary build artifacts…")
    for folder in [BUILD_DIR, DIST_DIR]:
        if folder.exists():
            shutil.rmtree(folder, ignore_errors=True)
    
    for spec in BASE_DIR.glob("*.spec"):
        try:
            spec.unlink()
        except OSError:
            pass
            
    if VERSION_FILE.exists():
        try:
            VERSION_FILE.unlink()
        except OSError:
            pass
    print("✨ Clean complete.")


def build_pyinstaller(onefile: bool = True, console: bool = False):
    """Build executable using PyInstaller with full asset embedding."""
    print_banner(f"Building {APP_DISPLAY_NAME} v{VERSION} Executable via PyInstaller")

    # Ensure dependencies
    try:
        import PyInstaller
    except ImportError:
        print("📥 PyInstaller not found. Installing PyInstaller…")
        subprocess.check_call([sys.executable, "-m", "pip", "install", "pyinstaller"])

    # Ensure icon & version info
    icon_path = ensure_icon()
    generate_version_info()
    ctk_path = find_customtkinter_path()

    # Build command flags
    sep = os.path.pathsep  # ';' on Windows, ':' on Unix
    cmd = [
        sys.executable,
        "-m",
        "PyInstaller",
        "--name",
        APP_NAME,
        "--noconfirm",
        "--clean",
        "--noupx",
    ]

    if onefile:
        cmd.append("--onefile")
    else:
        cmd.append("--onedir")

    if not console:
        cmd.append("--noconsole")

    if icon_path.exists():
        cmd.extend(["--icon", str(icon_path)])

    if VERSION_FILE.exists():
        cmd.extend(["--version-file", str(VERSION_FILE)])

    # Add custom assets (logo directory and CustomTkinter theme files)
    logo_src = BASE_DIR / "logo"
    if logo_src.exists():
        cmd.extend(["--add-data", f"{logo_src}{sep}logo"])

    cmd.extend(["--add-data", f"{ctk_path}{sep}customtkinter"])

    # Hidden imports
    hidden_imports = [
        "PIL",
        "PIL.Image",
        "PIL.ImageDraw",
        "PIL.ImageTk",
        "customtkinter",
        "darkdetect",
        "packaging",
        "packaging.version",
        "packaging.specifiers",
        "packaging.requirements",
        "tkinter",
        "tkinter.filedialog",
        "selenium",
        "selenium.webdriver",
        "selenium.webdriver.firefox.service",
        "selenium.webdriver.firefox.options",
        "selenium.webdriver.common.by",
        "selenium.webdriver.common.keys",
        "selenium.webdriver.support.ui",
        "selenium.webdriver.support.expected_conditions",
        "selenium.common.exceptions",
        "webdriver_manager",
        "webdriver_manager.firefox",
        "webdriver_manager.core.download_manager",
        "webdriver_manager.core.file_manager",
        "webdriver_manager.core.os_manager",
        "webdriver_manager.core.driver_cache",
        "cryptography",
        "cryptography.fernet",
        "requests",
        "urllib3",
        "certifi",
        "charset_normalizer",
        "idna",
        "json",
        "webbrowser",
    ]
    for imp in hidden_imports:
        cmd.extend(["--hidden-import", imp])

    # Exclude unused tooling modules to minimize bundle size and AV false-positive surface
    for unused in ("setuptools", "pkg_resources", "keyring", "jaraco", "pydoc", "doctest", "unittest", "test"):
        cmd.extend(["--exclude-module", unused])

    # Collect runtime data files needed for HTTPS & theme portability
    cmd.extend(["--collect-data", "certifi"])

    # Entry point script
    cmd.append(str(BASE_DIR / MAIN_SCRIPT))

    print("\n🚀 Executing PyInstaller build command:")
    print(" ".join(cmd))
    print("\n⏳ Building executable (please wait)…")

    res = subprocess.run(cmd, cwd=str(BASE_DIR))
    if res.returncode != 0:
        print("\n❌ PyInstaller build failed! Check output above.")
        sys.exit(res.returncode)

    # Post-build summary
    output_exe = DIST_DIR / f"{APP_NAME}.exe" if onefile else DIST_DIR / APP_NAME / f"{APP_NAME}.exe"
    if not onefile and (DIST_DIR / APP_NAME).is_dir():
        zip_base = DIST_DIR / f"{APP_NAME}-v{VERSION}-Portable"
        shutil.make_archive(str(zip_base), "zip", root_dir=str(DIST_DIR), base_dir=APP_NAME)
        print(f"🗜️  Portable ZIP created: {zip_base}.zip")
    if output_exe.exists():
        size_mb = output_exe.stat().st_size / (1024 * 1024)
        print_banner(f"BUILD SUCCESSFUL!")
        print(f"  📦 Executable Path : {output_exe}")
        print(f"  📏 File Size        : {size_mb:.2f} MB")
        print(f"  🎉 App Name        : {APP_DISPLAY_NAME} v{VERSION}")
        print(f"  👤 Author          : {AUTHOR}")
        print("=" * 70)
    else:
        print(f"\n⚠️  Build completed, dist directory: {DIST_DIR}")


def inject_tkinter_into_briefcase():
    """Copy system Tcl/Tk and tkinter into Briefcase app environment."""
    py_prefix = Path(sys.base_prefix)
    briefcase_app_dir = BASE_DIR / "build" / "instajection" / "windows" / "app" / "src"
    
    if not briefcase_app_dir.exists():
        return

    # Find target python / app_packages directory in Briefcase build
    target_pkgs = briefcase_app_dir / "app_packages"
    target_py = briefcase_app_dir / "python"
    
    targets = [briefcase_app_dir]
    if target_py.exists():
        targets.append(target_py)
    if target_pkgs.exists():
        targets.append(target_pkgs)

    print("🎨 Injecting Tkinter & Tcl/Tk binaries into Briefcase bundle…")
    
    # 1. Copy tkinter package from system Lib
    sys_tkinter = py_prefix / "Lib" / "tkinter"
    if sys_tkinter.exists() and target_pkgs.exists():
        dest_tkinter = target_pkgs / "tkinter"
        if not dest_tkinter.exists():
            shutil.copytree(sys_tkinter, dest_tkinter)
            print("  ✅ Copied Lib/tkinter")

    # 2. Copy DLLs (_tkinter.pyd, tcl86t.dll, tk86t.dll)
    dlls_dir = py_prefix / "DLLs"
    if dlls_dir.exists():
        for dll_name in ["_tkinter.pyd", "tcl86t.dll", "tk86t.dll", "tcl86.dll", "tk86.dll", "zlib1.dll", "zlib.dll"]:
            src_dll = dlls_dir / dll_name
            if src_dll.exists():
                for dest_dir in targets:
                    shutil.copy2(src_dll, dest_dir / dll_name)
                print(f"  ✅ Copied {dll_name}")

    # 3. Copy tcl library directory if present
    sys_tcl = py_prefix / "tcl"
    if sys_tcl.exists():
        for dest_dir in targets:
            dest_tcl = dest_dir / "tcl"
            if not dest_tcl.exists():
                shutil.copytree(sys_tcl, dest_tcl)
                print(f"  ✅ Copied tcl/ library directory to {dest_dir.name}")

    # 4. Copy logo directory to Briefcase target locations
    logo_dir = BASE_DIR / "logo"
    if logo_dir.exists():
        app_sub_dir = briefcase_app_dir / "app"
        if app_sub_dir.exists():
            targets.append(app_sub_dir)
        for dest_dir in targets:
            dest_logo = dest_dir / "logo"
            if dest_logo.exists():
                shutil.rmtree(dest_logo, ignore_errors=True)
            shutil.copytree(logo_dir, dest_logo)
            print(f"  ✅ Copied logo/ directory to {dest_dir.name}")


def add_desktop_shortcut_to_wxs():
    """Patch Briefcase's instajection.wxs to automatically create a Desktop Shortcut on MSI installation."""
    wxs_path = BASE_DIR / "build" / "instajection" / "windows" / "app" / "instajection.wxs"
    if not wxs_path.exists():
        return

    content = wxs_path.read_text(encoding="utf-8")
    if 'Id="DesktopFolder"' in content:
        return

    desktop_xml = """        <StandardDirectory Id="DesktopFolder">
            <Component Id="DesktopShortcutComponent" Guid="e8f9a0b1-c2d3-4e5f-a6b7-c8d9e0f1a2b3">
                <Shortcut
                    Id="DesktopShortcut1"
                    Name="INSTAJECTION"
                    Icon="ProductIcon"
                    Description="Instagram Profile Downloader — Images, Reels and Highlights"
                    Target="[INSTALLFOLDER]INSTAJECTION.exe"
                    WorkingDirectory="INSTALLFOLDER" />
                <RegistryValue
                    Root="HKMU"
                    Key="Software\\APPROX\\INSTAJECTION"
                    Name="desktop_shortcut"
                    Type="integer"
                    Value="1"
                    KeyPath="yes" />
            </Component>
        </StandardDirectory>"""

    content = content.replace("<Feature", desktop_xml + "\n\n        <Feature")
    content = content.replace(
        '<ComponentRef Id="ApplicationShortcuts" />',
        '<ComponentRef Id="ApplicationShortcuts" />\n            <ComponentRef Id="DesktopShortcutComponent" />'
    )
    
    wxs_path.write_text(content, encoding="utf-8")
    print("🖥️  Desktop shortcut component injected into instajection.wxs")


def build_briefcase():
    """Build application using BeeWare Briefcase toolchain."""
    print_banner(f"Building {APP_DISPLAY_NAME} v{VERSION} via BeeWare Briefcase")

    try:
        import briefcase
    except ImportError:
        print("📥 BeeWare Briefcase not found. Installing briefcase…")
        subprocess.check_call([sys.executable, "-m", "pip", "install", "briefcase"])

    ensure_icon()
    generate_briefcase_pyproject()

    # Clean existing briefcase build dir to force fresh template creation
    briefcase_app_dir = BASE_DIR / "build" / "instajection"
    if briefcase_app_dir.exists():
        print("🧹 Removing old briefcase app template to refresh resources…")
        shutil.rmtree(briefcase_app_dir, ignore_errors=True)

    print("\n🐝 Running BeeWare Briefcase workflow (create -> build -> package)…")
    
    # 1. Create app structure
    cmd_create = [sys.executable, "-m", "briefcase", "create", "--no-input"]
    print(f"\n▶ Executing: {' '.join(cmd_create)}")
    res = subprocess.run(cmd_create, cwd=str(BASE_DIR))
    if res.returncode != 0:
        print(f"\n❌ BeeWare Briefcase command failed: {' '.join(cmd_create)}")
        sys.exit(res.returncode)

    # 2. Inject Tkinter, logo & Desktop shortcut into Briefcase environment
    inject_tkinter_into_briefcase()
    add_desktop_shortcut_to_wxs()

    # 3. Build & Package app
    other_commands = [
        [sys.executable, "-m", "briefcase", "build", "--no-input"],
        [sys.executable, "-m", "briefcase", "package", "--no-input"],
    ]

    for cmd in other_commands:
        print(f"\n▶ Executing: {' '.join(cmd)}")
        res = subprocess.run(cmd, cwd=str(BASE_DIR))
        if res.returncode != 0:
            print(f"\n❌ BeeWare Briefcase command failed: {' '.join(cmd)}")
            sys.exit(res.returncode)

    # 4. Also create a standalone Portable ZIP from the built Briefcase src/ directory
    briefcase_src = BASE_DIR / "build" / "instajection" / "windows" / "app" / "src"
    if briefcase_src.is_dir():
        DIST_DIR.mkdir(parents=True, exist_ok=True)
        portable_dir = DIST_DIR / f"{APP_DISPLAY_NAME}-v{VERSION}-Portable"
        if portable_dir.exists():
            shutil.rmtree(portable_dir, ignore_errors=True)
        shutil.copytree(briefcase_src, portable_dir)
        zip_base = DIST_DIR / f"{APP_DISPLAY_NAME}-v{VERSION}-Portable"
        shutil.make_archive(str(zip_base), "zip", root_dir=str(DIST_DIR), base_dir=portable_dir.name)
        print(f"🗜️  Briefcase Portable Folder : {portable_dir}")
        print(f"🗜️  Briefcase Portable ZIP    : {zip_base}.zip")

    print_banner("BeeWare Briefcase Build & Packaging Complete!")


def main():
    parser = argparse.ArgumentParser(
        description=f"Advanced Executable Builder for {APP_DISPLAY_NAME}"
    )
    parser.add_argument(
        "--briefcase",
        action="store_true",
        help="Build using BeeWare Briefcase framework (briefcase create/build/package)",
    )
    parser.add_argument(
        "--onedir",
        action="store_true",
        help="Build as a folder distribution instead of single-file EXE",
    )
    parser.add_argument(
        "--console",
        action="store_true",
        help="Enable debug console window in built EXE",
    )
    parser.add_argument(
        "--clean",
        action="store_true",
        help="Clean build and dist directories and exit",
    )

    args = parser.parse_args()

    if args.clean:
        clean_build_dirs()
        return

    if args.briefcase:
        build_briefcase()
    else:
        build_pyinstaller(onefile=not args.onedir, console=args.console)


if __name__ == "__main__":
    main()
