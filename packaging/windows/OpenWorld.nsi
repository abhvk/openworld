Unicode True
!include "MUI2.nsh"

!ifndef ROOT_DIR
  !define ROOT_DIR "..\.."
!endif
!ifndef UV_DIR
  !define UV_DIR "${ROOT_DIR}\vendor"
!endif
!ifndef OUTPUT_FILE
  !define OUTPUT_FILE "${ROOT_DIR}\dist\OpenWorld-Setup.exe"
!endif

Name "OpenWorld"
Caption "OpenWorld Setup"
OutFile "${OUTPUT_FILE}"
InstallDir "$LOCALAPPDATA\Programs\OpenWorld"
InstallDirRegKey HKCU "Software\OpenWorld" "InstallLocation"
RequestExecutionLevel user
SetCompressor /SOLID lzma
ShowInstDetails show
ShowUnInstDetails show

VIProductVersion "1.0.0.0"
VIAddVersionKey "ProductName" "OpenWorld"
VIAddVersionKey "FileDescription" "OpenWorld Windows Installer"
VIAddVersionKey "FileVersion" "1.0.0.0"
VIAddVersionKey "CompanyName" "OpenWorld"

!define MUI_ABORTWARNING
!define MUI_WELCOMEPAGE_TEXT "OpenWorld is a Windows desktop OSINT and network-intelligence workstation. Setup installs the launcher; the application files are downloaded from the configured public GitHub repository on first run."
!define MUI_FINISHPAGE_RUN "$INSTDIR\uvw.exe"
!define MUI_FINISHPAGE_RUN_PARAMETERS 'run --no-project --python 3.12 launcher.py'
!define MUI_FINISHPAGE_RUN_TEXT "Launch OpenWorld"

!insertmacro MUI_PAGE_WELCOME
!insertmacro MUI_PAGE_INSTFILES
!insertmacro MUI_PAGE_FINISH
!insertmacro MUI_UNPAGE_CONFIRM
!insertmacro MUI_UNPAGE_INSTFILES
!insertmacro MUI_LANGUAGE "English"

Section "OpenWorld" SecOpenWorld
  SectionIn RO
  SetShellVarContext current
  SetOutPath "$INSTDIR"

  File /oname=uv.exe "${UV_DIR}\uv.exe"
  File /oname=uvw.exe "${UV_DIR}\uvw.exe"
  File /oname=launcher.py "${ROOT_DIR}\launcher.py"
  File /oname=web.py "${ROOT_DIR}\web.py"
  File /oname=repo.txt "${ROOT_DIR}\repo.txt"

  CreateDirectory "$SMPROGRAMS\OpenWorld"
  CreateShortcut "$SMPROGRAMS\OpenWorld\OpenWorld.lnk" "$INSTDIR\uvw.exe" 'run --no-project --python 3.12 launcher.py' "$INSTDIR\uv.exe" 0 SW_SHOWNORMAL "" "Launch OpenWorld"
  CreateShortcut "$DESKTOP\OpenWorld.lnk" "$INSTDIR\uvw.exe" 'run --no-project --python 3.12 launcher.py' "$INSTDIR\uv.exe" 0 SW_SHOWNORMAL "" "Launch OpenWorld"

  WriteUninstaller "$INSTDIR\uninstall.exe"
  WriteRegStr HKCU "Software\OpenWorld" "InstallLocation" "$INSTDIR"
  WriteRegStr HKCU "Software\Microsoft\Windows\CurrentVersion\Uninstall\OpenWorld" "DisplayName" "OpenWorld"
  WriteRegStr HKCU "Software\Microsoft\Windows\CurrentVersion\Uninstall\OpenWorld" "DisplayVersion" "1.0.0"
  WriteRegStr HKCU "Software\Microsoft\Windows\CurrentVersion\Uninstall\OpenWorld" "InstallLocation" "$INSTDIR"
  WriteRegStr HKCU "Software\Microsoft\Windows\CurrentVersion\Uninstall\OpenWorld" "UninstallString" '"$INSTDIR\uninstall.exe"'
SectionEnd

Section "Uninstall"
  SetShellVarContext current
  Delete "$DESKTOP\OpenWorld.lnk"
  Delete "$SMPROGRAMS\OpenWorld\OpenWorld.lnk"
  RMDir "$SMPROGRAMS\OpenWorld"

  Delete "$INSTDIR\launcher.py"
  Delete "$INSTDIR\web.py"
  Delete "$INSTDIR\repo.txt"
  Delete "$INSTDIR\uv.exe"
  Delete "$INSTDIR\uvw.exe"
  Delete "$INSTDIR\uninstall.exe"
  RMDir "$INSTDIR"

  DeleteRegKey HKCU "Software\Microsoft\Windows\CurrentVersion\Uninstall\OpenWorld"
  DeleteRegKey HKCU "Software\OpenWorld"
SectionEnd
