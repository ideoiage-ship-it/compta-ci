// Remplace l'icone et les informations de version de l'executable Windows sans avoir besoin de Wine.
const path = require("path");
const fs = require("fs");
exports.default = async function (context) {
  if (context.electronPlatformName !== "win32") return;
  const ResEdit = require("resedit");
  const exe = path.join(context.appOutDir, context.packager.appInfo.productFilename + ".exe");
  const pe = ResEdit.NtExecutable.from(fs.readFileSync(exe));
  const res = ResEdit.NtExecutableResource.from(pe);
  const ico = ResEdit.Data.IconFile.from(fs.readFileSync(path.join(context.packager.projectDir, "build", "icon.ico")));
  const groupes = ResEdit.Resource.IconGroupEntry.fromEntries(res.entries);
  if (!groupes.length) throw new Error("Aucun groupe d'icones dans l'executable");
  for (const g of groupes) ResEdit.Resource.IconGroupEntry.replaceIconsForResource(res.entries, g.id, g.lang, ico.icones ? ico.icones.map(i => i.data) : ico.icons.map(i => i.data));
  const vi = ResEdit.Resource.VersionInfo.fromEntries(res.entries)[0];
  if (vi) {
    vi.setStringValues({ lang: 1033, codepage: 1200 }, {
      FileDescription: "Compta-CI", ProductName: "Compta-CI", CompanyName: "Compta-CI",
      LegalCopyright: "Compta-CI", OriginalFilename: "Compta-CI.exe", InternalName: "Compta-CI"
    });
    vi.outputToResourceEntries(res.entries);
  }
  res.outputResource(pe);
  fs.writeFileSync(exe, Buffer.from(pe.generate()));
};
