// lider.js – Augenlider und Stimmungen, gemeinsam für die Augen-Seite (augen.js) und den Zwilling
// im Viewer (viewer.js, Augen auf pibs Bildschirm). So sehen beide gleich aus.
//
// Ein Lid ist kein eigenes 3D-Teil, sondern eine Fläche vor dem Auge mit einem Shader: Für jeden
// Bildpunkt wird ausgerechnet, ob er unter dem Ober- oder Unterlid liegt (dann weiß wie der Bildschirm),
// mit weichem Rand, leichtem Schatten unter dem Oberlid und einem feinen Lidstrich.
// Maße in Augapfel-Radien (Radius = 1); die Fläche ist 2,3 × 3,2 groß und wird mit dem Auge skaliert.

import * as THREE from "three";

export const LID_BREITE = 2.3, LID_HOEHE = 3.2;

export function lidMaterial(extra = {}) {
  return new THREE.ShaderMaterial({
    transparent: true, depthTest: false, depthWrite: false, ...extra,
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

// Stimmungen über die Lider: oben/unten = Lidhöhe (Augapfel-Radius = 1), neigung = schräges Oberlid.
// Je Auge [erstes Auge, zweites Auge]: nur bei „skeptisch“ verschieden.
export const STIMMUNGEN = {
  neutral:    { oben: [0.42, 0.42], unten: [-0.78, -0.78], neigung: 0 },
  freundlich: { oben: [0.40, 0.40], unten: [-0.45, -0.45], neigung: -0.06 },  // Unterlider hoch = Lächeln
  muede:      { oben: [0.02, 0.02], unten: [-0.72, -0.72], neigung: 0.05 },
  skeptisch:  { oben: [0.12, 0.45], unten: [-0.62, -0.70], neigung: 0.18 },
  erstaunt:   { oben: [0.66, 0.66], unten: [-0.86, -0.86], neigung: 0 },
  angestrengt:{ oben: [0.16, 0.16], unten: [-0.42, -0.42], neigung: -0.22 }, // zusammengekniffen, innen tiefer
};

export const neuesLid = () => ({ oben: 0.42, unten: -0.78, neigung: 0 });

// Blinzeln: alle 2,5–7 s, manchmal zweimal kurz hintereinander. Liefert 1 = offen … 0 = zu.
export function blinzler() {
  let start = -1, naechstes = performance.now() + 2500;
  return {
    jetzt() { start = performance.now(); },
    offen(zeit) {
      if (zeit > naechstes) {
        start = zeit;
        naechstes = zeit + (Math.random() < 0.15 ? 350 : 2500 + Math.random() * 4500);
      }
      const t = (zeit - start) / 180;              // ein Blinzeln dauert ca. 180 ms
      if (start < 0 || t > 1) return 1;
      return Math.abs(1 - 2 * t) ** 1.5;
    },
  };
}

// Lider eines Auges nachführen: Stimmung + Blickrichtung (Blick nach oben hebt die Lider, nach unten
// senkt sie) + Blinzeln. lid = Zustand aus neuesLid(), i = Nummer des Auges (0/1), blick > 0 = nach oben.
export function liderNachfuehren(material, lid, stimmung, i, blick, offen, dt) {
  const st = STIMMUNGEN[stimmung] ?? STIMMUNGEN.neutral;
  const sollOben = st.oben[i] + 0.9 * blick, sollUnten = st.unten[i] + 0.35 * blick;
  const f = 1 - Math.exp(-10 * dt);                     // Stimmungswechsel weich überblenden
  lid.oben += (sollOben - lid.oben) * f;
  lid.unten += (sollUnten - lid.unten) * f;
  lid.neigung += (st.neigung - lid.neigung) * f;
  const zu = -0.42 + 0.25 * blick;                      // hier treffen sich die Lider beim Blinzeln
  const u = material.uniforms;
  u.oben.value = zu + (lid.oben - zu) * offen;
  u.unten.value = zu + (lid.unten - zu) * Math.min(1, offen * 1.6);   // Unterlid bewegt sich weniger
  u.neigung.value = lid.neigung;
  u.spiegel.value = i ? -1 : 1;
  u.auf.value = offen;
}
