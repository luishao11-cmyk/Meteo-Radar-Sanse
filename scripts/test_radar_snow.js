const assert = require("node:assert/strict");
const fs = require("node:fs");
const html = fs.readFileSync("index.html", "utf8");

const legend = "* El dato marcado corresponde únicamente a nieve: se utiliza ARPEGE Europe (Météo-France, resolución aproximada 11 km) porque AROME HD no proporciona ese dato. El resto de datos de AROME sigue siendo AROME HD.";

assert.match(html, /class="model-name"[^>]*>AROME\*<\/div>/, "La tarjeta debe llamarse AROME*");
assert.ok(html.includes(legend), "Debe aparecer la leyenda acordada literalmente");
assert.match(html, /const arpege = data\?\.snow_models\?\.arpege/, "La nieve de AROME* debe leerse de snow_models.arpege");
assert.match(html, /return modelUsable\(arpege\) \? hourly\(arpege\) : null;/, "Si ARPEGE no está disponible, la nieve debe quedar sin dato");
assert.ok(!html.includes("get(h.snowfall"), "Ningún gráfico debe leer la nieve directamente de AROME HD");
assert.match(html, /data: sumWindow\(snowH, "snowfall"\)/, "El gráfico de nieve acumulada debe usar la serie ARPEGE");
assert.match(html, /const snowVals=times\.map\(t=>\{const i=snowIdx\.get\(t\)/, "El detalle diario debe alinear nieve por hora desde ARPEGE");
assert.match(html, /const snowValues=reference\.map\(ms=>\{const i=snowIndex\.get\(ms\)/, "El análisis 24/48 h debe alinear nieve por hora desde ARPEGE");
console.log("OK: tarjeta AROME*, leyenda y tres vistas de nieve usan ARPEGE Europe exclusivamente.");
