// augen.js – zwei Augen für pibs Gesichts-Bildschirm (three.js)
//
// Die Augen schauen auf einen Punkt im Raum vor dem Bildschirm. Woher der Punkt kommt:
//   1. Gesichtsquelle (Kamera auf dem Pi): URL-Parameter ?quelle=http://pib.local:8080/gesicht.json
//      (mehrere mit Komma: die erste, die gerade jemanden sieht, zählt)
//      Erwartetes JSON: {"gesicht": {"u": -0.2, "v": 0.1, "abstand_m": 1.3}}  oder  {"gesicht": null}
//      u, v = Lage im Kamerabild, -1 … 1 (u nach rechts, v nach oben, aus Sicht der Kamera),
//      abstand_m = Entfernung (optional, z. B. aus der Tiefenkamera der OAK).
//   2. Maus oder Finger (zum Ausprobieren am PC oder auf dem Touch-Bildschirm)
//   3. Niemand da: Die Augen sehen sich in Ruhe um.
//
// Aufbau eines Auges: Augapfel (Kugel), Iris (Scheibe mit gemalter Textur, läuft weich ins Weiß aus),
// Pupille, Glanzpunkte – und davor eine Lid-Maske (Shader): Ober- und Unterlid sind weiß wie der
// Bildschirm und gehen mit weichem Rand und leichtem Schatten ins Auge über. So wirkt das Auge
// eingebettet statt „glubschig“. Die Lider folgen dem Blick, blinzeln und zeigen Stimmungen.

import * as THREE from "three";

const $ = (id) => document.getElementById(id);
const PARAM = new URLSearchParams(location.search);
const speicher = {
  lesen: (k, std) => { try { return localStorage.getItem("augen." + k) ?? std; } catch { return std; } },
  schreiben: (k, v) => { try { localStorage.setItem("augen." + k, v); } catch { /* egal */ } },
};

// ------------------------------------------------------------------ Szene
const renderer = new THREE.WebGLRenderer({ antialias: true });
renderer.setPixelRatio(window.devicePixelRatio);
renderer.setClearColor(0xffffff);
document.body.appendChild(renderer.domElement);

const szene = new THREE.Scene();
const kamera = new THREE.PerspectiveCamera(28, 1, 0.1, 100);
kamera.position.set(0, 0, 14);

szene.add(new THREE.AmbientLight(0xffffff, 0.75));
const licht = new THREE.DirectionalLight(0xffffff, 1.5);
licht.position.set(-4, 5, 8);
szene.add(licht);
const gegenlicht = new THREE.DirectionalLight(0xdfe8ff, 0.35);
gegenlicht.position.set(5, -3, 4);
szene.add(gegenlicht);

// Iris-Textur: radiale Fasern, dunkler Rand (Limbus), helle Zone um die Pupille
function irisTextur(farbe) {
  const n = 512, c = document.createElement("canvas");
  c.width = c.height = n;
  const g = c.getContext("2d"), m = n / 2;
  const basis = new THREE.Color(farbe), hell = basis.clone().lerp(new THREE.Color(1, 1, 1), 0.35);
  const dunkel = basis.clone().multiplyScalar(0.45);
  const verlauf = g.createRadialGradient(m, m, n * 0.1, m, m, m);
  verlauf.addColorStop(0, "#" + hell.getHexString());
  verlauf.addColorStop(0.45, "#" + basis.getHexString());
  // Außen: dunkler Ring (Limbus), der weich ins Weiß des Augapfels ausläuft (statt harter Kante)
  verlauf.addColorStop(0.74, "#" + dunkel.getHexString());
  verlauf.addColorStop(0.84, "rgba(20,22,26,0.85)");
  verlauf.addColorStop(1, "rgba(255,255,255,0)");
  g.fillStyle = verlauf;
  g.fillRect(0, 0, n, n);
  // Fasern
  for (let i = 0; i < 700; i++) {
    const w = Math.random() * Math.PI * 2, r0 = n * (0.1 + Math.random() * 0.1), r1 = n * (0.3 + Math.random() * 0.18);
    g.strokeStyle = Math.random() < 0.5 ? `rgba(255,255,255,${0.05 + Math.random() * 0.12})`
                                        : `rgba(0,0,0,${0.06 + Math.random() * 0.14})`;
    g.lineWidth = 1 + Math.random() * 2;
    g.beginPath();
    g.moveTo(m + Math.cos(w) * r0, m + Math.sin(w) * r0);
    g.lineTo(m + Math.cos(w + (Math.random() - 0.5) * 0.08) * r1, m + Math.sin(w + (Math.random() - 0.5) * 0.08) * r1);
    g.stroke();
  }
  // Krause (zackiger Ring um die Pupille)
  g.strokeStyle = "rgba(255,255,255,0.18)";
  g.lineWidth = 6;
  g.beginPath();
  for (let i = 0; i <= 64; i++) {
    const w = (i / 64) * Math.PI * 2, r = n * (0.2 + 0.015 * Math.sin(i * 7));
    i ? g.lineTo(m + Math.cos(w) * r, m + Math.sin(w) * r) : g.moveTo(m + Math.cos(w) * r, m + Math.sin(w) * r);
  }
  g.stroke();
  const t = new THREE.CanvasTexture(c);
  t.colorSpace = THREE.SRGBColorSpace;
  return t;
}

const IRIS_R = 0.5;
const IRIS_AUSSEN = IRIS_R * 1.18;                  // Scheibe etwas größer: der Rand läuft dort weich aus
const irisMaterial = new THREE.MeshStandardMaterial({ roughness: 0.45, transparent: true });

function aufKugel(geo, r) {
  const p = geo.attributes.position;
  for (let i = 0; i < p.count; i++) p.setZ(i, Math.sqrt(r * r - p.getX(i) ** 2 - p.getY(i) ** 2));
  geo.computeVertexNormals();
  return geo;
}

function lidMaterial() {
  return new THREE.ShaderMaterial({
    transparent: true, depthTest: false, depthWrite: false,
    uniforms: { oben: { value: 0.42 }, unten: { value: -0.78 }, neigung: { value: 0 },
                weich: { value: 0.12 }, spiegel: { value: 1 }, auf: { value: 1 } },
    vertexShader: `varying vec2 p;
      void main() { p = position.xy; gl_Position = projectionMatrix * modelViewMatrix * vec4(position, 1.0); }`,
    fragmentShader: `varying vec2 p;
      uniform float oben, unten, neigung, weich, spiegel, auf;   // auf: 1 = offen, 0 = zu (Blinzeln)
      void main() {
        float x = p.x * spiegel;                         // spiegel: Neigung beim zweiten Auge umdrehen
        // Mandelform: die Augenwinkel liegen innerhalb der Augapfel-Kugel (|x| < 0.92), sonst sähe man
        // an der Seite den Rand der Kugel
        // beim Schließen werden beide Lidkanten zu einem sanften gemeinsamen Bogen (geschlossenes Auge)
        float yOben = oben - mix(0.18, 0.85, auf) * x * x + neigung * x * auf;
        float yUnten = unten + mix(-0.18, 0.55, auf) * x * x;
        float dOben = yOben - p.y, dUnten = p.y - yUnten;
        float rand = 0.92 - length(vec2(p.x, (p.y + 0.2) * 0.35));   // runde Begrenzung der Winkel
        float d = min(min(dOben, dUnten), rand);                       // > 0: im offenen Auge
        float lid = 1.0 - smoothstep(-0.01, weich, d);                // 1 = Lid (weiß)
        float innen = smoothstep(0.0, 0.03, d);
        float schatten = innen * (0.30 * exp(-max(dOben, 0.0) / 0.11) + 0.10 * exp(-max(dUnten, 0.0) / 0.06));
        float a = clamp(schatten, 0.0, 0.7) * (1.0 - lid);
        float alpha = lid + a;
        vec3 farbe = (vec3(1.0) * lid + vec3(0.42, 0.44, 0.48) * a) / max(alpha, 1e-4);
        // feiner Lidstrich an der Oberlidkante – bleibt auch bei geschlossenem Auge sichtbar
        float strich = 0.5 * exp(-pow(dOben / 0.028, 2.0)) * smoothstep(-0.12, 0.05, rand)
                     * smoothstep(-0.05, 0.0, yOben - yUnten);        // nur, wo das Auge ist
        farbe = mix(farbe, vec3(0.30, 0.32, 0.36), strich);
        gl_FragColor = vec4(farbe, max(alpha, strich));
      }`,
  });
}

function augeBauen() {
  const halter = new THREE.Group();                 // bleibt stehen: Rand, Glanzpunkt, Blinzeln
  const apfel = new THREE.Group();                  // dreht sich zum Ziel
  halter.add(apfel);

  apfel.add(new THREE.Mesh(new THREE.SphereGeometry(1, 64, 48),
    new THREE.MeshPhysicalMaterial({ color: 0xffffff, emissive: 0x8a8c90, roughness: 0.5, clearcoat: 0.5, clearcoatRoughness: 0.3 })));
  // Iris und Pupille: Scheiben (mit vielen Ringen, damit sie sich biegen lassen), deren Punkte auf die
  // Kugeloberfläche gelegt werden – die Textur bleibt rund
  const iris = new THREE.Mesh(aufKugel(new THREE.RingGeometry(0, IRIS_AUSSEN, 64, 16), 1.004), irisMaterial);
  apfel.add(iris);
  const pupille = new THREE.Mesh(aufKugel(new THREE.RingGeometry(0, IRIS_R * 0.42, 48, 8), 1.01),
    new THREE.MeshBasicMaterial({ color: 0x050607 }));
  apfel.add(pupille);

  // Lider: eine Fläche vor dem Auge. Der Shader rechnet für jeden Bildpunkt aus, ob er unter dem Ober-
  // oder Unterlid liegt (dann weiß wie der Hintergrund) – mit weichem Rand, leichtem Schatten unter dem
  // Oberlid und einem feinen Lidstrich. Die Lidhöhen kommen als Zahlen (uniforms) aus bild().
  const lider = new THREE.Mesh(new THREE.PlaneGeometry(2.3, 3.2), lidMaterial());
  lider.position.z = 1.25;
  lider.renderOrder = 10;
  halter.add(lider);
  // Glanzpunkt: fest, unabhängig von der Blickrichtung – wirkt lebendig
  const glanz = new THREE.Mesh(new THREE.CircleGeometry(0.11, 32), new THREE.MeshBasicMaterial({ color: 0xffffff,
    transparent: true, opacity: 0.92 }));
  glanz.position.set(-0.24, 0.27, 1.02);
  halter.add(glanz);
  const glanz2 = glanz.clone();
  glanz2.scale.setScalar(0.45);
  glanz2.position.set(0.13, 0.08, 1.02);
  halter.add(glanz2);

  for (const g of [glanz, glanz2]) g.renderOrder = 5;
  szene.add(halter);
  return { halter, apfel, pupille, lider, lid: { oben: 0.42, unten: -0.78, neigung: 0 } };
}

const augen = [augeBauen(), augeBauen()];

// ------------------------------------------------------------------ Einstellungen
const einst = {
  iris: speicher.lesen("iris", PARAM.get("iris") ? "#" + PARAM.get("iris") : "#c8102e"),   // Schulfarbe Rot
  abstand: +speicher.lesen("abstand", 2.35),
  groesse: +speicher.lesen("groesse", 1),
  hoehe: +speicher.lesen("hoehe", 0.3),
};

// Stimmungen über die Lider: oben/unten = Lidhöhe (Augapfel-Radius = 1), neigung = schräges Oberlid.
// Je Auge [rechts im Bild = pibs linkes Auge, links im Bild = pibs rechtes]: bei „skeptisch“ verschieden.
const STIMMUNGEN = {
  neutral:    { oben: [0.42, 0.42], unten: [-0.78, -0.78], neigung: 0 },
  freundlich: { oben: [0.40, 0.40], unten: [-0.45, -0.45], neigung: -0.06 },  // Unterlider hoch = Lächeln
  muede:      { oben: [0.02, 0.02], unten: [-0.72, -0.72], neigung: 0.05 },
  skeptisch:  { oben: [0.12, 0.45], unten: [-0.62, -0.70], neigung: 0.18 },
  erstaunt:   { oben: [0.66, 0.66], unten: [-0.86, -0.86], neigung: 0 },
};
let stimmung = STIMMUNGEN[PARAM.get("stimmung")] ? PARAM.get("stimmung") : "neutral";
function stimmungSetzen(name) {
  if (!STIMMUNGEN[name]) return;
  stimmung = name;
  if ($("stimmung")) $("stimmung").value = name;
}
$("stimmung").value = stimmung;
$("stimmung").addEventListener("change", () => stimmungSetzen($("stimmung").value));

function anwenden() {
  irisMaterial.map?.dispose();
  irisMaterial.map = irisTextur(einst.iris);
  irisMaterial.needsUpdate = true;
  augen.forEach((a, i) => {
    a.halter.position.set((i ? 1 : -1) * einst.abstand / 2 * einst.groesse * 1.0, einst.hoehe, 0);
    a.halter.userData.groesse = einst.groesse;
  });
}

for (const k of ["iris", "abstand", "groesse", "hoehe"]) {
  $(k).value = einst[k];
  $(k).addEventListener("input", () => {
    einst[k] = k === "iris" ? $(k).value : +$(k).value;
    speicher.schreiben(k, einst[k]);
    anwenden();
  });
}
anwenden();

function einstellungenUmschalten() {
  $("einstellungen").hidden = !$("einstellungen").hidden;
  document.body.style.cursor = $("einstellungen").hidden ? "none" : "auto";
}
window.addEventListener("keydown", (e) => {
  if (e.key === "e" || e.key === "E") einstellungenUmschalten();
  if (e.key === "b" || e.key === "B") blinzeln();
  const nr = "12345".indexOf(e.key);
  if (nr >= 0) stimmungSetzen(Object.keys(STIMMUNGEN)[nr]);
  if (e.key === "f" || e.key === "F") document.documentElement.requestFullscreen?.();
});
window.addEventListener("dblclick", einstellungenUmschalten);

// ------------------------------------------------------------------ Wohin schauen?
// Ziel ist ein Punkt im Raum vor dem Bildschirm (Einheiten der Szene: Augapfel-Radius = 1;
// der Bildschirm ist z = 0, ein Betrachter in 1 m Entfernung steht bei z = 25).
const PRO_METER = 25;                               // Szeneneinheiten je Meter (Augapfel-Radius 1 ≈ 4 cm)
const KAMERA_UEBER_AUGEN = 0.08 * PRO_METER;        // die OAK sitzt etwa 8 cm über den Augen
const ziel = new THREE.Vector3(0, 0, PRO_METER);    // dorthin schauen die Augen gerade
const wunsch = new THREE.Vector3(0, 0, PRO_METER);  // dorthin sollen sie
let letzteEingabe = -1e9;                           // Zeitpunkt der letzten Maus/Gesichts-Meldung
let quelleAktiv = false;

window.addEventListener("pointermove", (e) => {
  if (!$("maus").checked || quelleAktiv) return;
  const x = (e.clientX / innerWidth) * 2 - 1, y = -((e.clientY / innerHeight) * 2 - 1);
  // Maus wie eine Person in 60 cm Abstand behandeln: Bildschirmrand ≈ 30° zur Seite, 20° nach oben/unten
  const d = 0.6 * PRO_METER;
  wunsch.set(x * Math.tan(0.52) * d, y * Math.tan(0.35) * d, d);
  letzteEingabe = performance.now();

});

// Gesichtsquelle(n) abfragen (falls angegeben), ca. 15-mal pro Sekunde. Mehrere Quellen mit Komma
// getrennt: Es zählt die erste, die gerade jemanden sieht – z. B. erst die Hand während der Kalibrierung
// (Port 8080), sonst eine Person (Port 8081). Nicht laufende Quellen werden einfach übersprungen.
const QUELLEN = (PARAM.get("quelle") || "").split(",").map((q) => q.trim()).filter(Boolean);
async function abfragen(url) {
  const antwort = await fetch(url, { cache: "no-store", signal: AbortSignal.timeout(500) });
  return (await antwort.json()).gesicht;
}
async function quelleAbfragen() {
  const ergebnisse = await Promise.allSettled(QUELLEN.map(abfragen));
  const i = ergebnisse.findIndex((e) => e.status === "fulfilled" && e.value);
  const g = i >= 0 ? ergebnisse[i].value : null;
  const erreichbar = ergebnisse.filter((e) => e.status === "fulfilled").length;
  $("status").textContent = g ? `Gesichtsquelle: ${QUELLEN[i]} – erkannt`
    : `Gesichtsquellen: ${erreichbar} von ${QUELLEN.length} erreichbar – niemand zu sehen`;
  quelleAktiv = !!g;
  if (g) {
    const abstand = (g.abstand_m ?? 1.2) * PRO_METER;
    // Die Kamera schaut in dieselbe Richtung wie der Bildschirm: rechts im Kamerabild
    // ist vom Betrachter aus links → x spiegeln.
    // Bildwinkel der OAK-D Lite (Farbkamera, 16:9): waagerecht ±34,5° (tan = 0,69), senkrecht ±21° (tan = 0,39)
    wunsch.set(-g.u * abstand * 0.69, g.v * abstand * 0.39 + KAMERA_UEBER_AUGEN, abstand);
    letzteEingabe = performance.now();
  }
  setTimeout(quelleAbfragen, 66);
}
if (QUELLEN.length) quelleAbfragen();

// Umsehen, wenn niemand da ist: alle paar Sekunden ein neuer, zufälliger Blickpunkt
let naechsterBlick = 0;
function umsehen(jetzt) {
  if (!$("umsehen").checked || jetzt - letzteEingabe < 4000 || jetzt < naechsterBlick) return;
  const geradeaus = Math.random() < 0.35;
  wunsch.set(geradeaus ? 0 : (Math.random() - 0.5) * 30, geradeaus ? 1 : (Math.random() - 0.4) * 14, PRO_METER);
  naechsterBlick = jetzt + 1500 + Math.random() * 3000;
}

// ------------------------------------------------------------------ Blinzeln und Pupille
let blinzelStart = -1, naechstesBlinzeln = performance.now() + 2500;
function blinzeln() { blinzelStart = performance.now(); }

function lidOffen(jetzt) {           // 1 = offen, 0 = zu
  if (jetzt > naechstesBlinzeln) {
    blinzeln();
    // manchmal zweimal kurz hintereinander
    naechstesBlinzeln = jetzt + (Math.random() < 0.15 ? 350 : 2500 + Math.random() * 4500);
  }
  const t = (jetzt - blinzelStart) / 180;          // ein Blinzeln dauert ca. 180 ms
  if (blinzelStart < 0 || t > 1) return 1;
  return Math.abs(1 - 2 * t) ** 1.5;
}

// ------------------------------------------------------------------ Bewegung
let vorher = performance.now(), mikro = new THREE.Vector3(), naechsteMikro = 0;

function bild(jetzt) {
  const dt = Math.min(0.05, (jetzt - vorher) / 1000);
  vorher = jetzt;
  umsehen(jetzt);

  // kleine, ruckartige Mikrobewegungen (Mikrosakkaden) wirken lebendig
  if (jetzt > naechsteMikro) {
    mikro.set((Math.random() - 0.5) * 0.35, (Math.random() - 0.5) * 0.25, 0);
    naechsteMikro = jetzt + 400 + Math.random() * 1600;
  }
  const soll = wunsch.clone().add(mikro);
  // großer Sprung → schnelle Blickbewegung (Sakkade), sonst sanft folgen
  const k = soll.distanceTo(ziel) > 3 ? 22 : 9;
  ziel.lerp(soll, 1 - Math.exp(-k * dt));

  // augen.lidFest = 0 … 1 hält die Lider fest (0 = zu, z. B. „pib schläft“), null = normal blinzeln
  const offen = window.augen?.lidFest ?? lidOffen(jetzt);
  const naehe = THREE.MathUtils.clamp(1 - (ziel.z - 0.3 * PRO_METER) / (1.5 * PRO_METER), 0, 1);   // nah = kleine Pupille
  const pupille = 0.42 + 0.06 * Math.sin(jetzt / 2300) + 0.05 * naehe;
  for (const a of augen) {
    a.halter.updateMatrixWorld();
    a.apfel.lookAt(ziel);
    // Natürliche Grenzen: ein menschliches Auge dreht bequem etwa ±25° zur Seite, 17° nach oben und
    // 20° nach unten. Weich begrenzt (tanh): je näher an der Grenze, desto langsamer – kein hartes Anschlagen.
    const e = new THREE.Euler().setFromQuaternion(a.apfel.quaternion, "YXZ");
    const weich = (w, max) => max * Math.tanh(w / max);
    e.y = weich(e.y, 0.44);
    e.x = e.x < 0 ? weich(e.x, 0.3) : weich(e.x, 0.35);         // x < 0: nach oben
    a.apfel.quaternion.setFromEuler(e);
    const g = a.halter.userData.groesse ?? 1;
    a.halter.scale.set(g, g, g);
    a.pupille.scale.set(pupille / 0.42, pupille / 0.42, 1);   // nur in der Fläche verändern

    // Lider: Stimmung + Blickrichtung (Blick nach oben hebt die Lider, nach unten senkt sie) + Blinzeln
    const st = STIMMUNGEN[stimmung], i = augen.indexOf(a);
    const blick = -e.x;                                   // > 0: nach oben
    const sollOben = st.oben[i] + 0.9 * blick, sollUnten = st.unten[i] + 0.35 * blick;
    const f = 1 - Math.exp(-10 * dt);                     // Stimmungswechsel weich überblenden
    a.lid.oben += (sollOben - a.lid.oben) * f;
    a.lid.unten += (sollUnten - a.lid.unten) * f;
    a.lid.neigung += (st.neigung - a.lid.neigung) * f;
    const zu = -0.42 + 0.25 * blick;                      // hier treffen sich die Lider beim Blinzeln
    const u = a.lider.material.uniforms;
    u.oben.value = zu + (a.lid.oben - zu) * offen;
    u.unten.value = zu + (a.lid.unten - zu) * Math.min(1, offen * 1.6);   // Unterlid bewegt sich weniger
    u.neigung.value = a.lid.neigung;
    u.spiegel.value = i ? -1 : 1;
    u.auf.value = offen;
  }
  renderer.render(szene, kamera);
}

function groesse() {
  renderer.setSize(innerWidth, innerHeight, false);
  kamera.aspect = innerWidth / innerHeight;
  // beide Augen sollen immer ganz aufs Bild passen, auch im Hochformat
  const breite = (einst.abstand + 2.6) * einst.groesse, hoehe = 3.2 * einst.groesse;
  const ausBreite = 2 * Math.atan(breite / 2 / 14 / kamera.aspect), ausHoehe = 2 * Math.atan(hoehe / 2 / 14);
  kamera.fov = THREE.MathUtils.radToDeg(Math.max(ausBreite, ausHoehe));
  kamera.updateProjectionMatrix();
}
window.addEventListener("resize", groesse);
for (const k of ["abstand", "groesse"]) $(k).addEventListener("input", groesse);
groesse();
renderer.setAnimationLoop(bild);

window.augen = { wunsch, ziel, blinzeln, einst, irisMaterial, stimmungSetzen, STIMMUNGEN, lidFest: null };   // zum Ausprobieren in der Konsole
