; Installateur Windows de Compta-CI (genere a partir du dossier dist/win-unpacked).
Unicode true
!define NOM "Compta-CI"
!define VERSION "2.4.0"
!define EXE "Compta-CI.exe"
!define CLE_DESINST "Software\Microsoft\Windows\CurrentVersion\Uninstall\Compta-CI"

Name "${NOM}"
OutFile "dist\Compta-CI-Installation-${VERSION}.exe"
InstallDir "$LOCALAPPDATA\Programs\Compta-CI"
InstallDirRegKey HKCU "Software\Compta-CI" "Dossier"
RequestExecutionLevel user
SetCompressor /SOLID lzma
SetCompressorDictSize 64
BrandingText "${NOM} ${VERSION}"

VIProductVersion "2.4.0.0"
VIAddVersionKey /LANG=1036 "ProductName" "${NOM}"
VIAddVersionKey /LANG=1036 "FileDescription" "Installation de ${NOM}"
VIAddVersionKey /LANG=1036 "FileVersion" "${VERSION}"
VIAddVersionKey /LANG=1036 "ProductVersion" "${VERSION}"
VIAddVersionKey /LANG=1036 "LegalCopyright" "${NOM}"

!include "MUI2.nsh"
!include "LogicLib.nsh"
!define MUI_ICON "build\icon.ico"
!define MUI_UNICON "build\icon.ico"
!define MUI_ABORTWARNING
!define MUI_FINISHPAGE_RUN "$INSTDIR\${EXE}"
!define MUI_FINISHPAGE_RUN_TEXT "Lancer Compta-CI"
!insertmacro MUI_PAGE_WELCOME
!insertmacro MUI_PAGE_DIRECTORY
!insertmacro MUI_PAGE_INSTFILES
!insertmacro MUI_PAGE_FINISH
!insertmacro MUI_UNPAGE_CONFIRM
!insertmacro MUI_UNPAGE_INSTFILES
!insertmacro MUI_LANGUAGE "French"

Section "Compta-CI" SecApp
  SectionIn RO
  ; ferme une ancienne version encore ouverte (fermeture normale d'abord, pour que la base s'arrete proprement)
  nsExec::Exec 'taskkill /IM "${EXE}"'
  Pop $0
  ${If} $0 == 0
    Sleep 10000
  ${EndIf}
  nsExec::Exec 'taskkill /F /IM "${EXE}"'
  Pop $0
  Sleep 500
  ; mise a jour : l'ancien moteur est remplace en entier, les donnees de l'utilisateur ne sont jamais touchees
  RMDir /r "$INSTDIR\resources\moteur"
  SetOutPath "$INSTDIR"
  File /r "dist\win-unpacked\*.*"
  WriteUninstaller "$INSTDIR\Desinstaller Compta-CI.exe"
  CreateShortCut "$DESKTOP\Compta-CI.lnk" "$INSTDIR\${EXE}" "" "$INSTDIR\${EXE}" 0
  CreateDirectory "$SMPROGRAMS\Compta-CI"
  CreateShortCut "$SMPROGRAMS\Compta-CI\Compta-CI.lnk" "$INSTDIR\${EXE}" "" "$INSTDIR\${EXE}" 0
  CreateShortCut "$SMPROGRAMS\Compta-CI\Desinstaller Compta-CI.lnk" "$INSTDIR\Desinstaller Compta-CI.exe"
  WriteRegStr HKCU "Software\Compta-CI" "Dossier" "$INSTDIR"
  WriteRegStr HKCU "${CLE_DESINST}" "DisplayName" "${NOM}"
  WriteRegStr HKCU "${CLE_DESINST}" "DisplayVersion" "${VERSION}"
  WriteRegStr HKCU "${CLE_DESINST}" "Publisher" "${NOM}"
  WriteRegStr HKCU "${CLE_DESINST}" "DisplayIcon" "$INSTDIR\${EXE}"
  WriteRegStr HKCU "${CLE_DESINST}" "InstallLocation" "$INSTDIR"
  WriteRegStr HKCU "${CLE_DESINST}" "UninstallString" '"$INSTDIR\Desinstaller Compta-CI.exe"'
  WriteRegDWORD HKCU "${CLE_DESINST}" "NoModify" 1
  WriteRegDWORD HKCU "${CLE_DESINST}" "NoRepair" 1
SectionEnd

Section "Uninstall"
  nsExec::Exec 'taskkill /IM "${EXE}"'
  Pop $0
  ${If} $0 == 0
    Sleep 10000
  ${EndIf}
  nsExec::Exec 'taskkill /F /IM "${EXE}"'
  Pop $0
  Sleep 500
  Delete "$DESKTOP\Compta-CI.lnk"
  Delete "$SMPROGRAMS\Compta-CI\Compta-CI.lnk"
  Delete "$SMPROGRAMS\Compta-CI\Desinstaller Compta-CI.lnk"
  RMDir "$SMPROGRAMS\Compta-CI"
  DeleteRegKey HKCU "${CLE_DESINST}"
  DeleteRegKey HKCU "Software\Compta-CI"
  RMDir /r "$INSTDIR"
  ; Les donnees comptables (AppData\Local\Compta-CI) sont conservees volontairement.
  MessageBox MB_OK|MB_ICONINFORMATION "Compta-CI est désinstallé.$\r$\n$\r$\nVos données comptables sont conservées dans :$\r$\n$LOCALAPPDATA\Compta-CI$\r$\nSupprimez ce dossier uniquement si vous voulez les effacer définitivement."
SectionEnd
