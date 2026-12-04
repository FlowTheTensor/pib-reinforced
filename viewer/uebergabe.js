// uebergabe.js – Würfel hinhalten, pib nimmt ihn mit dem gelernten Netz (Reinforcement Learning).
//
// Das Netz wurde in Webots trainiert (rl/pib_uebergabe_env.py, SAC, 200.000 Schritte) und mit
// werkzeuge/netz_exportieren.py nach modell/uebergabe_netz.json exportiert. Hier rechnet der Browser
// es selbst nach: 23 Zahlen rein, 7 Zahlen raus – alle 64 ms, genau wie im Training.
//
// Was pib sieht (Beobachtung, 23 Zahlen) – nur das, was am echten pib auch die Kamera liefert:
//    6  seine eigenen Befehle (Gelenkwinkel, auf −1…1 umgerechnet) – NICHT die wahren Winkel
//    3  wo der Würfel relativ zur Handfläche ist (× 10, also in Dezimetern)
//    3  Richtung der Handflächen-Normale, 3 Richtung der Finger
//    1  Griff (−1 offen … 1 zu), 7 die letzte Aktion
// Was pib tut (Aktion, 7 Zahlen, je −1…1): 6 Gelenke ändern (höchstens 0,03 rad je Schritt) + Griff.
//
// Unterschiede zur Webots-Simulation (hier gibt es keine Physik):
//  - Der Mensch hält den Würfel starr (in Webots: weiche Feder, Hand zittert, Würfel weicht aus).
//  - „Mensch lässt los“, wenn der Griff ≥ 60 % ist und der Würfel höchstens 4,5 cm von der
//    Auflagestelle entfernt ist (in Webots: ≥ 3 Teile der Hand berühren den Würfel).
//  - Danach klebt der Würfel an der Hand; öffnet pib die Hand, fällt er herunter.
//  - Der Durchhang der Servos wird wie im Training nachgebildet (Last ÷ Steifigkeit, dazu Spiel).

import * as THREE from "three";

const GRAD = Math.PI / 180;
// --- wie in rl/pib_uebergabe_env.py ---
const GELENKE = ["shoulder_vertical_right", "shoulder_horizontal_right", "upper_arm_right",
                 "elbow_right", "forearm_right", "wrist_right"];
const KURZ = ["Schulter ↕", "Schulter ↔", "Oberarm", "Ellbogen", "Unterarm", "Handgelenk", "Griff"];
const FINGER = ["thumb_right_proximal", "thumb_right_distal", "index_right_proximal", "index_right_distal",
                "middle_right_proximal", "middle_right_distal", "ring_right_proximal", "ring_right_distal",
                "pinky_right_proximal", "pinky_right_distal"];
const DAUMEN = "thumb_right_opposition";
const BEREIT = [-30, 75, 0, 20, -73, -30].map((g) => g * GRAD);   // Handfläche oben, vor der rechten Brust
const WUERFEL = 0.07, HANDMITTE = 0.045, AUFLAGE = WUERFEL / 2 + 0.003;
const MAX_DELTA = 0.03, TAKT_MS = 64, MAX_SCHRITTE = 200, HALTEN_SCHRITTE = 45;
const LOSLASSEN_GRIFF = 0.6, LOSLASSEN_ABSTAND = 0.045;
const BEREICH = 0.15;                     // im Training: Würfel 4–14 cm von der Auflagestelle
const STEIFIGKEIT_SCHULTER = [15, 50], STEIFIGKEIT_REST = [40, 120], SPIEL = 1.5 * GRAD;
const MASSEN = { "urdf_elbow-lower_2": 0.35, "urdf_palm_right": 0.45 };
const FARBEN = ["#40cc4d", "#f259a6", "#fa8c26", "#fad933"];       // wie die echten Würfel

// ------------------------------------------------------------------ Das Netz
// Jede Schicht: y = W·x + b. Dazwischen ReLU (negative Werte → 0), am Ende tanh (→ −1…1).
function base64Float(text) {
  const bytes = Uint8Array.from(atob(text), (c) => c.charCodeAt(0));
  return new Float32Array(bytes.buffer);
}

function netzLaden(json) {
  return json.schichten.map((s) => ({ n: s.eingaenge, m: s.ausgaenge, W: base64Float(s.W), b: base64Float(s.b) }));
}

export function netzRechnen(netz, eingabe) {
  let x = Float32Array.from(eingabe);
  netz.forEach((s, i) => {
    const y = new Float32Array(s.m);
    for (let j = 0; j < s.m; j++) {
      let summe = s.b[j];
      const zeile = j * s.n;
      for (let k = 0; k < s.n; k++) summe += s.W[zeile + k] * x[k];
      y[j] = i < netz.length - 1 ? Math.max(0, summe) : Math.tanh(summe);
    }
    x = y;
  });
  return Array.from(x);
}

// ------------------------------------------------------------------ Einrichten
// ctx kommt aus viewer.js: szene, welt, kamera, renderer, steuerung, koerper, gelenkDrehung,
// zuordnung, motorRoh, anzeigen
export async function uebergabeEinrichten(ctx) {
  const $ = (id) => document.getElementById(id);
  const json = await fetch("modell/uebergabe_netz.json").then((r) => r.json());
  const netz = netzLaden(json);

  // Selbsttest: gleiche Eingabe wie beim Export → gleiche Aktion wie in Python?
  const probe = netzRechnen(netz, json.probe.eingabe);
  const abweichung = Math.max(...probe.map((a, i) => Math.abs(a - json.probe.aktion[i])));
  const netzOk = abweichung < 1e-4;
  $("ueNetz").textContent = `Netz: ${json.quelle} · 23 → 256 → 256 → 7 · ` +
    (netzOk ? "Selbsttest ok" : `Selbsttest FEHLER (${abweichung.toFixed(4)})`);

  // Zwilling-Gelenk → Cerebra-Motor (für Regler und „Pose senden“)
  const motorVon = {};
  for (const [motor, m] of Object.entries(ctx.zuordnung.motoren)) for (const g of m.gelenke) motorVon[g] = motor;
  const cerebraGrad = (gelenk, rad) => {
    const m = ctx.zuordnung.motoren[motorVon[gelenk]];
    return (rad / GRAD - m.versatz) / m.vorzeichen;
  };
  const unten = GELENKE.map((g) => ctx.gelenkDrehung[g].min);
  const oben = GELENKE.map((g) => ctx.gelenkDrehung[g].max);
  const klemmen = (q) => q.map((v, i) => Math.min(oben[i], Math.max(unten[i], v)));

  // --- Würfel, Hand des Menschen, erlaubter Bereich (alles im Webots-Koordinatensystem der Gruppe welt)
  const wuerfel = new THREE.Mesh(new THREE.BoxGeometry(WUERFEL, WUERFEL, WUERFEL),
    new THREE.MeshStandardMaterial({ color: FARBEN[0], roughness: 0.8 }));
  const menschenhand = new THREE.Mesh(new THREE.BoxGeometry(0.085, 0.1, 0.03),
    new THREE.MeshStandardMaterial({ color: "#edc2a3", roughness: 0.9 }));
  menschenhand.position.set(0, 0, -0.052);
  wuerfel.add(menschenhand);
  const bereich = new THREE.Mesh(new THREE.SphereGeometry(BEREICH, 32, 20),
    new THREE.MeshBasicMaterial({ color: 0xc8102e, transparent: true, opacity: 0.06, depthWrite: false }));
  const auflageMarke = new THREE.Mesh(new THREE.SphereGeometry(0.006, 12, 8), new THREE.MeshBasicMaterial({ color: 0xc8102e }));
  for (const o of [wuerfel, bereich, auflageMarke]) { o.visible = false; ctx.welt.add(o); }

  // --- Zustand einer Übergabe
  const z = { modus: "aus", qSoll: BEREIT.slice(), griff: -1, letzte: new Array(7).fill(0), schritte: 0,
              steif: [40, 40, 80, 80, 80, 80], spiel: new Array(6).fill(0), losgelassen: false, gehalten: 0,
              anbindung: null, fingerDeckel: 1, fallV: 0, timer: null, durchhangCm: 0, abstand: 0 };

  const hand = () => ctx.koerper["urdf_palm_right"];
  const wq = new THREE.Quaternion();
  function lokal(obj) {                          // Lage eines Körpers im Koordinatensystem von welt
    ctx.welt.updateMatrixWorld(true);
    const m = new THREE.Matrix4().copy(ctx.welt.matrixWorld).invert().multiply(obj.matrixWorld);
    const p = new THREE.Vector3(), q = new THREE.Quaternion();
    m.decompose(p, q, new THREE.Vector3());
    return { p, q };
  }
  function handLage() {                          // Handflächenmitte, Normale, Fingerrichtung, Auflagestelle
    const { p, q } = lokal(hand());
    const normale = new THREE.Vector3(1, 0, 0).applyQuaternion(q);
    const finger = new THREE.Vector3(0, -1, 0).applyQuaternion(q);
    const mitte = p.clone().addScaledVector(finger, HANDMITTE);
    return { mitte, normale, finger, auflage: mitte.clone().addScaledVector(normale, AUFLAGE), q };
  }

  // --- Servomodell: Durchhang = Schwerkraft-Drehmoment ÷ Steifigkeit (wie im Training)
  function armRoh(q) { GELENKE.forEach((g, i) => ctx.gelenkSetzen(g, q[i])); }
  function energie(q) {
    armRoh(q);
    let e = 0;
    for (const [teil, masse] of Object.entries(MASSEN)) e += masse * 9.81 * lokal(ctx.koerper[teil]).p.z;
    return e;
  }
  function durchhang(q) {
    const e0 = energie(q), d = new Array(6).fill(0);
    for (let j = 0; j < 5; j++) {                // Handgelenk trägt fast nichts
      const qq = q.slice(); qq[j] += 1e-3;
      d[j] = (energie(qq) - e0) / 1e-3 / z.steif[j];
    }
    return d;
  }

  // Arm und Finger stellen: sichtbar ist, wo der Arm wirklich hinkommt (Befehl + Spiel − Durchhang)
  function stellen() {
    armRoh(z.qSoll);
    const sollHand = handLage().mitte;
    let qIst = z.qSoll;
    if ($("ueDurchhang").checked) {
      const d = durchhang(z.qSoll);
      qIst = klemmen(z.qSoll.map((v, i) => v + z.spiel[i] - d[i]));
    }
    const motoren = [];
    GELENKE.forEach((g, i) => { ctx.motorRoh(motorVon[g], cerebraGrad(g, qIst[i])); motoren.push(motorVon[g]); });
    const anteil = Math.min((z.griff + 1) / 2, z.fingerDeckel);   // Finger stoppen am Würfel
    for (const f of FINGER) { ctx.motorRoh(motorVon[f], cerebraGrad(f, anteil * Math.PI / 2)); motoren.push(motorVon[f]); }
    ctx.motorRoh(motorVon[DAUMEN], cerebraGrad(DAUMEN, 0.6 * Math.PI / 2)); motoren.push(motorVon[DAUMEN]);
    ctx.anzeigen([...new Set(motoren)]);
    z.durchhangCm = handLage().mitte.distanceTo(sollHand) * 100;
  }

  function beobachtung() {
    const h = handLage();
    const rel = wuerfel.position.clone().sub(h.auflage);
    z.abstand = rel.length();
    const norm = z.qSoll.map((v, i) => (v - (oben[i] + unten[i]) / 2) / ((oben[i] - unten[i]) / 2));
    return [...norm, rel.x * 10, rel.y * 10, rel.z * 10, h.normale.x, h.normale.y, h.normale.z,
            h.finger.x, h.finger.y, h.finger.z, z.griff, ...z.letzte];
  }

  // --- Anzeige
  const balken = $("ueBalken");
  balken.innerHTML = KURZ.map((k, i) => `<div class="ue-zeile"><span>${k}</span><div class="ue-spur">` +
    `<div class="ue-wert" id="ueB${i}"></div></div><code id="ueZ${i}">0,00</code></div>`).join("");
  function zeigen(aktion, text) {
    aktion.forEach((a, i) => {
      const b = $(`ueB${i}`);
      b.style.left = `${50 + Math.min(0, a) * 50}%`; b.style.width = `${Math.abs(a) * 50}%`;
      $(`ueZ${i}`).textContent = a.toFixed(2).replace(".", ",");
    });
    if (text) $("ueStatus").textContent = text;
    $("ueWerte").textContent = (`Schritt ${z.schritte} · Würfel ${(z.abstand * 100).toFixed(1)} cm von der Handfläche · ` +
      `Arm hängt ${z.durchhangCm.toFixed(1)} cm durch`).replace(/\./g, ",");
  }

  // --- Ablauf
  function anhalten() { clearInterval(z.timer); z.timer = null; $("ueStart").textContent = "Übergabe starten"; }

  function bereitmachen() {                      // Arm in Bereitschaft, neue Servo-Eigenschaften
    anhalten();
    const zufall = (a, b) => a + Math.random() * (b - a);
    z.steif = [zufall(...STEIFIGKEIT_SCHULTER), zufall(...STEIFIGKEIT_SCHULTER), ...[0, 0, 0, 0].map(() => zufall(...STEIFIGKEIT_REST))];
    z.spiel = GELENKE.map(() => zufall(-SPIEL, SPIEL));
    Object.assign(z, { qSoll: BEREIT.slice(), griff: -1, letzte: new Array(7).fill(0), schritte: 0,
                       losgelassen: false, gehalten: 0, anbindung: null, fingerDeckel: 1, fallV: 0 });
    stellen();
    armRoh(BEREIT);                              // Bereich um die Auflagestelle ohne Durchhang
    const mitte = handLage().auflage;
    stellen();
    bereich.position.copy(mitte);
    wuerfel.visible = bereich.visible = true;
    menschenhand.visible = true;
    auflageMarke.visible = true; auflageMarke.position.copy(handLage().auflage);
    z.modus = "bereit";
    return mitte;
  }

  $("ueSetzen").onclick = () => {
    const mitte = bereitmachen();
    wuerfel.position.copy(mitte).add(new THREE.Vector3(0.02, -0.06, 0.07));
    wuerfel.rotation.set(0, 0, (Math.random() - 0.5) * 0.8);
    wuerfel.material.color.set(FARBEN[Math.floor(Math.random() * FARBEN.length)]);
    z.abstand = wuerfel.position.distanceTo(handLage().auflage);
    zeigen(new Array(7).fill(0), "Würfel mit der Maus verschieben (roter Bereich), dann „Übergabe starten“.");
  };

  $("ueStart").onclick = () => {
    if (z.timer) { anhalten(); zeigen(z.letzte, "Angehalten."); return; }
    if (z.modus !== "bereit") {                  // nach einer Übergabe: gleicher Würfel, neuer Versuch
      const pos = wuerfel.position.clone(), drehung = wuerfel.rotation.z;
      const mitte = bereitmachen();
      // heruntergefallen (außerhalb des Bereichs)? Dann wieder an die Startstelle
      wuerfel.position.copy(pos.distanceTo(mitte) <= BEREICH + 1e-6 ? pos : mitte.clone().add(new THREE.Vector3(0.02, -0.06, 0.07)));
      wuerfel.rotation.set(0, 0, drehung);
    }
    if (!wuerfel.visible) { $("ueSetzen").onclick(); }
    z.modus = "laeuft";
    bereich.visible = false;                     // der rote Bereich hilft nur beim Hinhalten
    $("ueStart").textContent = "Anhalten";
    // Takt halten, auch wenn der Rechner langsam zeichnet: verpasste Schritte nachholen (höchstens 4)
    const takt = TAKT_MS / Number($("ueTempo").value);
    let naechster = performance.now();
    z.timer = setInterval(() => {
      for (let n = 0; n < 4 && z.timer && performance.now() >= naechster; n++) { schritt(); naechster += takt; }
      if (performance.now() > naechster + 4 * takt) naechster = performance.now();
    }, takt / 2);
  };

  function schritt() {
    if (z.modus === "faellt") {                  // Würfel fällt zu Boden
      z.fallV += 9.81 * TAKT_MS / 1000;
      wuerfel.position.z = Math.max(WUERFEL / 2, wuerfel.position.z - z.fallV * TAKT_MS / 1000);
      if (wuerfel.position.z <= WUERFEL / 2) { anhalten(); z.modus = "fertig"; }
      return;
    }
    const aktion = netzRechnen(netz, beobachtung());
    z.letzte = aktion;
    z.qSoll = klemmen(z.qSoll.map((v, i) => v + aktion[i] * MAX_DELTA));
    z.griff = aktion[6];
    z.schritte++;
    stellen();

    const h = handLage();
    let text = z.losgelassen ? "Mensch hat losgelassen – pib hält den Würfel" : "pib greift nach dem Würfel – der Mensch hält ihn";
    if (!z.losgelassen) {
      z.abstand = wuerfel.position.distanceTo(h.auflage);
      if ((z.griff + 1) / 2 >= LOSLASSEN_GRIFF && z.abstand <= LOSLASSEN_ABSTAND) {
        z.losgelassen = true;
        menschenhand.visible = false;
        z.fingerDeckel = (z.griff + 1) / 2;      // weiter schließen geht nicht, der Würfel ist im Weg
        // Würfel an die Hand binden: seine Lage relativ zur Handfläche merken
        const inv = new THREE.Matrix4().compose(h.mitte, h.q, new THREE.Vector3(1, 1, 1)).invert();
        z.anbindung = inv.multiply(new THREE.Matrix4().compose(wuerfel.position, wuerfel.quaternion, new THREE.Vector3(1, 1, 1)));
      }
    } else {
      const m = new THREE.Matrix4().compose(h.mitte, h.q, new THREE.Vector3(1, 1, 1)).multiply(z.anbindung);
      m.decompose(wuerfel.position, wuerfel.quaternion, new THREE.Vector3());
      if ((z.griff + 1) / 2 < 0.35) {            // Hand geöffnet → Würfel fällt
        z.modus = "faellt"; z.fallV = 0;
        zeigen(aktion, "Hand geöffnet – Würfel heruntergefallen.");
        return;
      }
      if (++z.gehalten >= HALTEN_SCHRITTE) {
        anhalten(); z.modus = "fertig";
        zeigen(aktion, `Geschafft: Würfel übernommen und 3 Sekunden gehalten (${z.schritte} Schritte, ${(z.schritte * TAKT_MS / 1000).toFixed(1).replace(".", ",")} s).`);
        return;
      }
    }
    auflageMarke.position.copy(h.auflage);
    if (z.schritte >= MAX_SCHRITTE) {
      anhalten(); z.modus = "fertig";
      zeigen(aktion, "Zeit abgelaufen – pib hat den Würfel nicht übernommen.");
      return;
    }
    zeigen(aktion, text);
  }

  // --- Würfel mit der Maus verschieben (vor der Hand-Steuerung des Viewers abfangen)
  const strahl = new THREE.Raycaster(), maus = new THREE.Vector2();
  let zieh = null;
  const el = ctx.renderer.domElement;
  function strahlSetzen(ev) {
    const r = el.getBoundingClientRect();
    maus.set(((ev.clientX - r.left) / r.width) * 2 - 1, -((ev.clientY - r.top) / r.height) * 2 + 1);
    strahl.setFromCamera(maus, ctx.kamera);
  }
  el.addEventListener("pointerdown", (ev) => {
    if (!wuerfel.visible || z.timer || z.losgelassen) return;
    strahlSetzen(ev);
    const t = strahl.intersectObject(wuerfel, false)[0];
    if (!t) return;
    ev.stopImmediatePropagation();
    const blick = ctx.kamera.getWorldDirection(new THREE.Vector3());
    zieh = { ebene: new THREE.Plane().setFromNormalAndCoplanarPoint(blick, t.point),
             versatz: wuerfel.getWorldPosition(new THREE.Vector3()).sub(t.point) };
    ctx.steuerung.enabled = false;
    el.setPointerCapture(ev.pointerId);
  }, { capture: true });
  el.addEventListener("pointermove", (ev) => {
    strahlSetzen(ev);
    if (!zieh) {
      if (wuerfel.visible && !z.timer && strahl.intersectObject(wuerfel, false).length) {
        el.style.cursor = "move"; ev.stopImmediatePropagation();
      }
      return;
    }
    ev.stopImmediatePropagation();
    const p = strahl.ray.intersectPlane(zieh.ebene, new THREE.Vector3());
    if (!p) return;
    const lokalNeu = ctx.welt.worldToLocal(p.add(zieh.versatz));
    const weg = lokalNeu.sub(bereich.position);
    if (weg.length() > BEREICH) weg.setLength(BEREICH);   // nur dort, wo pib es gelernt hat
    wuerfel.position.copy(bereich.position).add(weg);
    $("ueWerte").textContent = `Würfel ${(wuerfel.position.distanceTo(handLage().auflage) * 100).toFixed(1).replace(".", ",")} cm von der Handfläche`;
    if (z.modus === "fertig") z.modus = "neu";
  }, { capture: true });
  el.addEventListener("pointerup", (ev) => {
    if (!zieh) return;
    ev.stopImmediatePropagation();
    zieh = null;
    ctx.steuerung.enabled = true;
    el.releasePointerCapture(ev.pointerId);
  }, { capture: true });

  $("ueEntfernen").onclick = () => {
    anhalten();
    for (const o of [wuerfel, bereich, auflageMarke]) o.visible = false;
    z.modus = "aus";
    zeigen(new Array(7).fill(0), "Kein Würfel.");
  };
  $("ueDurchhang").onchange = () => { if (z.modus !== "aus") stellen(); };

  // Für Tests in der Browser-Konsole
  return { z, wuerfel, bereich, netz, netzRechnen, beobachtung, handLage, schritt, bereitmachen,
           get netzOk() { return netzOk; } };
}
