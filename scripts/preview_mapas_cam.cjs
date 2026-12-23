// Validación con el conjunto de previsiones CAM recién actualizado.
const { chromium } = require("playwright");
const fs = require("node:fs");
const path = require("node:path");

(async () => {
  const out = path.join(process.cwd(), "artifacts", "preview-cam");
  fs.mkdirSync(out, { recursive: true });
  const browser = await chromium.launch({ headless: true });
  const errors = [];
  const failedRequests = [];
  const page = await browser.newPage({ viewport: { width: 1440, height: 1100 }, deviceScaleFactor: 1 });
  page.on("pageerror", error => errors.push(error.message));
  page.on("console", message => { if (message.type() === "error") errors.push(message.text()); });
  page.on("requestfailed", request => failedRequests.push({ url: request.url(), error: request.failure()?.errorText }));

  try {
    await page.goto("http://127.0.0.1:8765/index.html", { waitUntil: "domcontentloaded" });
    const homeLinks = await page.evaluate(() => ({
      maps: document.querySelectorAll('a[href="./mapas-cam.html"]').length,
      ensembles: document.querySelectorAll('a[href="./ensembles.html"]').length
    }));
    const ensembleResponse = await page.request.get("http://127.0.0.1:8765/data/ensemble.json");
    const ensemblePayload = ensembleResponse.ok() ? await ensembleResponse.json() : null;
    const ensembleChecks = {
      httpOk: ensembleResponse.ok(),
      models: Object.keys(ensemblePayload?.models || {}),
      usableModels: Object.values(ensemblePayload?.models || {}).filter(model => ["ok", "stale"].includes(model.status)).length,
      pageExists: (await page.request.get("http://127.0.0.1:8765/ensembles.html")).ok()
    };
    if (homeLinks.maps !== 1 || homeLinks.ensembles !== 1 || !ensembleChecks.httpOk ||
        ensembleChecks.usableModels < 1 || !ensembleChecks.pageExists) {
      throw new Error("La página principal no enlaza correctamente con MAPAS y Ensembles, o faltan sus datos.");
    }

    await page.goto("http://127.0.0.1:8765/mapas-cam.html", { waitUntil: "domcontentloaded" });
    await page.waitForTimeout(10000);
    await page.waitForSelector("#alerts .alert-card, #alerts .empty", { timeout: 10000 });
    const desktop = await page.evaluate(() => ({
      title: document.title,
      mapStatus: document.querySelector("#mapStatus")?.textContent,
      markers: document.querySelectorAll(".leaflet-marker-icon").length,
      rows: document.querySelectorAll("#summaryRows tr").length,
      boundary: document.querySelectorAll(".leaflet-overlay-pane path").length,
      updated: document.querySelector("#updated")?.textContent,
      leafletAvailable: typeof window.L !== "undefined",
      mapElement: !!document.querySelector("#map"),
      alertCards: document.querySelectorAll("#alerts .alert-card").length,
      alertText: document.querySelector("#alerts")?.innerText || ""
    }));

    // Pruebas de regresión: caducados fuera, próximos diferenciados y errores sin falso "sin avisos".
    const alertChecks = await page.evaluate(() => {
      const now = Date.now();
      const iso = offset => new Date(now + offset).toISOString();
      renderAlerts({ status: "ok", generated_at: iso(0), alerts: [{
        headline: "Aviso caducado de prueba", event: "Prueba", area: "Zona de prueba",
        severity: "Moderate", onset: iso(-7200000), expires: iso(-60000)
      }] });
      const expiredHidden = !document.querySelector("#alerts .alert-card") &&
        document.querySelector("#alerts").innerText.includes("Sin avisos oficiales activos");
      renderAlerts({ status: "ok", generated_at: iso(0), alerts: [{
        headline: "Aviso próximo de prueba", event: "Prueba", area: "Zona de prueba",
        severity: "Moderate", onset: iso(3600000), expires: iso(7200000)
      }] });
      const upcomingMarked = document.querySelector("#alerts .alert-state")?.textContent === "PRÓXIMO";
      renderAlerts({ status: "error", message: "Fallo de prueba" });
      const errorNotReportedAsClear = document.querySelector("#alerts").innerText.includes("No se ha podido consultar AEMET") &&
        !document.querySelector("#alerts").innerText.includes("Sin avisos oficiales");
      return { expiredHidden, upcomingMarked, errorNotReportedAsClear };
    });
    // Regresión específica: el icono debe representar el fenómeno predominante
    // de cada ventana, no arrastrar el fenómeno más intenso de las primeras horas.
    const horizonIconChecks = await page.evaluate(() => {
      const times = Array.from({length:72}, (_,i) => new Date(Date.UTC(2026,0,1,i)).toISOString().slice(0,16));
      const block = {hourly:{
        time:times,
        weather_code:Array(72).fill(0),
        precipitation:Array(72).fill(0), rain:Array(72).fill(0),
        cloud_cover:Array.from({length:72},(_,i)=>i<24?0:100),
        snowfall:Array(72).fill(0),temperature_2m:Array(72).fill(5)
      }};
      const snow = {hourly:{time:times,snowfall:Array(72).fill(0)}};
      const icons = [24,48,72].map(hours=>weatherFor(block,snow,0,hours)[0]);
      const aromeBlock={hourly:{time:times,weather_code:Array(72).fill(null),
        precipitation:Array(72).fill(null),rain:Array(72).fill(null),cloud_cover:Array(72).fill(null)}};
      const aromeNoSky=weatherFor(aromeBlock,snow,0,48);
      return {
        icons,
        expected:["☀️","🌤️","⛅"],
        changesAcrossHorizons:new Set(icons).size===3,
        aromeNoSky,
        aromeMarkedUnavailable:aromeNoSky[0]==="❔",
        passed:icons[0]==="☀️"&&icons[1]==="🌤️"&&icons[2]==="⛅"&&aromeNoSky[0]==="❔"
      };
    });
    const realHorizonIcons = await page.evaluate(() => {
      const result = {};
      for (const model of ["ecmwf", "gfs", "arome"]) {
        result[model] = {};
        for (const horizon of [24, 48, 72]) {
          const values = locations.map(location => summarize(location, model, horizon))
            .filter(Boolean).map(summary => ({
              icon: summary.icon, condition: summary.condition,
              weatherCode: summary.weatherCode, dataHours: summary.dataHours
            }));
          result[model][horizon] = values;
        }
      }
      return result;
    });
    // Comprobar la interfaz real: los nueve iconos del DOM deben corresponder
    // al modelo y horizonte seleccionados, no quedarse con los del render anterior.
    const renderedMarkerChecks = {};
    for (const model of ["ecmwf", "gfs"]) {
      renderedMarkerChecks[model] = {};
      await page.locator('[data-model="' + model + '"]').click();
      for (const horizon of [24, 48, 72]) {
        await page.locator('[data-horizon="' + horizon + '"]').click();
        await page.waitForTimeout(150);
        const observed = await page.locator(".leaflet-marker-icon .wx-marker .icon").allTextContents();
        const expected = await page.evaluate(({ model, horizon }) =>
          locations.map(location => summarize(location, model, horizon))
            .filter(Boolean).map(summary => summary.icon), { model, horizon });
        renderedMarkerChecks[model][horizon] = {
          observed, expected,
          match: observed.length === expected.length && observed.every((icon, index) => icon === expected[index])
        };
      }
    }
    // Restaurar el modelo/horizonte inicial antes de capturar la interfaz.
    await page.locator('[data-model="ecmwf"]').click();
    await page.locator('[data-horizon="24"]').click();
    await page.reload({ waitUntil: "domcontentloaded" });
    await page.waitForTimeout(10000);
    await page.waitForSelector("#alerts .alert-card, #alerts .empty", { timeout: 10000 });
    await page.screenshot({ path: path.join(out, "diagnostico-escritorio.png"), fullPage: true });

    await page.locator('[data-horizon="48"]').click();
    await page.waitForTimeout(250);
    const horizon48 = await page.evaluate(() => document.querySelector("#mapStatus")?.textContent);
    await page.locator('[data-horizon="72"]').click();
    await page.waitForTimeout(250);
    const horizon72 = await page.evaluate(() => document.querySelector("#mapStatus")?.textContent);

    let arome = {}, popup = "";

    arome = await page.evaluate(() => ({
      buttonDisabled: document.querySelector('[data-model="arome"]')?.disabled,
      buttonText: document.querySelector('[data-model="arome"]')?.textContent,
      coverageNoteVisible: !document.querySelector("#aromeNote")?.hidden,
      activeModel: document.querySelector("[data-model].active")?.dataset.model
    }));
    if (desktop.markers === 9) {
      await page.locator(".leaflet-marker-icon").first().click({ force: true });
      await page.waitForSelector("#locationOverlay:not([hidden])");
      popup = await page.locator("#locationCardContent").innerText();
      await page.waitForTimeout(3000);
      var popupPersistent = await page.locator("#locationOverlay:not([hidden])").count() === 1;
      var popupCentered = await page.evaluate(() => {
        const mapRect=document.querySelector("#map").getBoundingClientRect();
        const popupRect=document.querySelector(".location-card")?.getBoundingClientRect();
        return !!popupRect && Math.abs((popupRect.left+popupRect.width/2)-(mapRect.left+mapRect.width/2))<35 &&
          popupRect.left>=mapRect.left && popupRect.right<=mapRect.right &&
          popupRect.top>=mapRect.top && popupRect.bottom<=mapRect.bottom;
      });
      await page.locator("#locationCardClose").evaluate(el=>el.click());
      const beforeDrag = await page.evaluate(() => {
        map.dragging.enable();
        const p=map.getCenter();
        return {lat:p.lat,lng:p.lng};
      });
      const mapBox = await page.locator("#map").boundingBox();
      await page.mouse.move(mapBox.x+mapBox.width/2,mapBox.y+mapBox.height/2);
      await page.mouse.down();
      await page.mouse.move(mapBox.x+mapBox.width/2+110,mapBox.y+mapBox.height/2+65,{steps:8});
      await page.mouse.up();
      await page.waitForTimeout(300);
      const dragCheck = await page.evaluate(before => {
        const after=map.getCenter();
        return Math.abs(before.lat-after.lat)>0.001 || Math.abs(before.lng-after.lng)>0.001;
      },beforeDrag);
      await page.screenshot({ path: path.join(out, "mapas-cam-modelo.png"), fullPage: true });
    }

    await page.setViewportSize({ width: 390, height: 844 });
    await page.reload({ waitUntil: "domcontentloaded" });
    await page.waitForTimeout(10000);
    await page.screenshot({ path: path.join(out, "mapas-cam-movil.png"), fullPage: true });

    const report = { homeLinks, ensembleChecks, desktop, alertChecks, horizonIconChecks, realHorizonIcons, renderedMarkerChecks, horizon48, horizon72, arome, popup, popupPersistent: typeof popupPersistent !== "undefined" ? popupPersistent : null, popupCentered: typeof popupCentered !== "undefined" ? popupCentered : null, dragCheck: typeof dragCheck !== "undefined" ? dragCheck : null, pageErrors: errors, failedRequests };
    fs.writeFileSync(path.join(out, "resultado-preview.json"), JSON.stringify(report, null, 2));
    console.log(JSON.stringify(report, null, 2));
    if (homeLinks.maps !== 1 || homeLinks.ensembles !== 1 || !ensembleChecks.httpOk || ensembleChecks.usableModels < 1 || !ensembleChecks.pageExists || desktop.markers !== 9 || desktop.rows !== 9 || !horizon48?.includes("48 h") ||
        !horizon72?.includes("72 h") || arome.activeModel !== "ecmwf" ||
        !arome.buttonDisabled || !arome.coverageNoteVisible || arome.activeModel !== "ecmwf" || !popup.includes("Periodo:") ||
        !popup.includes("Temperatura máx.") || (typeof popupPersistent !== "undefined" && !popupPersistent) || (typeof popupCentered !== "undefined" && !popupCentered) || (typeof dragCheck !== "undefined" && !dragCheck) ||
        !(desktop.alertCards > 0
          ? (desktop.alertText.includes("ACTIVO") || desktop.alertText.includes("PRÓXIMO"))
          : desktop.alertText.includes("Sin avisos oficiales activos")) ||
        !horizonIconChecks.passed || Object.values(renderedMarkerChecks).some(byHorizon => Object.values(byHorizon).some(check => !check.match)) || !alertChecks.expiredHidden || !alertChecks.upcomingMarked ||
        !alertChecks.errorNotReportedAsClear || errors.length) process.exitCode = 1;
  } finally {
    await browser.close();
  }
})().catch(error => { console.error(error); process.exit(1); });
