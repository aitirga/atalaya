// What is left of the drum loop of each song: the pulse and the tempo with which a new rehearsal begins. And the
// ways to say a tempo with a finger or with a microphone. The stand's own takes precedence over a measurement.
import { useEffect, useRef, useState } from "../../vendor/preact-htm.js";
import { MIC_PROBLEMS, useSongMic } from "../songs-listen.js";
import { MIN_BPM, MAX_BPM, tapTempo } from "../songs-pulse.js";
import { PATTERNS, DRUMS } from "../songs-rhythm.js";
import { validVolume } from "../songs-volume.js";
import { readPref } from "../store.js";

export function rhythmSettings(key) {
  try {
    const { pattern, bpm, volume, countIn } = JSON.parse(readPref(key));
    const base = PATTERNS.find((one) => one.name === pattern.name);
    if (base && Array.isArray(pattern.rows) && pattern.rows.length === DRUMS.length &&
        pattern.rows.every((row) => typeof row === "string" && row.length === base.rows[0].length && /^[012]+$/.test(row)) &&
        Number.isInteger(bpm) && bpm >= MIN_BPM && bpm <= MAX_BPM && validVolume(volume)) {
      return { pattern: { ...base, rows: pattern.rows }, bpm, volume, countIn: !!countIn };
    }
  } catch {
    // No preferences yet, or an older format.
  }
  return { pattern: PATTERNS[0], bpm: 100, volume: 0.55, countIn: true };
}

export function useTempoInput(ear, change, capture) {
  const [message, setMessage] = useState("");
  const taps = useRef([]);
  const mic = useSongMic();
  const measuring = mic.state !== "off";
  const shared = ear && ear.state !== "off";
  const tempo = (n) => {
    setMessage("");
    change(Math.round(Math.min(MAX_BPM, Math.max(MIN_BPM, n))));
  };
  const useBeat = (value) => {
    tempo(value);
    setMessage(`Pulso detectado a ${value} BPM. Ajusta la velocidad si ha contado subdivisiones.`);
  };
  useEffect(() => {
    if (!mic.bpm) return;
    capture?.(mic);
    useBeat(mic.bpm);
    mic.stop();
  }, [mic.bpm]);
  useEffect(() => {
    if (mic.state !== "on") return undefined;
    const timeout = setTimeout(() => {
      mic.stop();
      setMessage("No distingo el pulso. Prueba con golpes regulares o márcalo aquí.");
    }, 14000);
    return () => clearTimeout(timeout);
  }, [mic.state]);
  const detect = () => {
    taps.current = [];
    setMessage("");
    if (shared) return ear.bpm && useBeat(ear.bpm);
    if (measuring) mic.stop();
    else mic.start();
  };
  const tap = () => {
    const heard = tapTempo(taps.current, performance.now() / 1000);
    if (heard) tempo(heard);
    setMessage(heard ? `Has marcado ${heard} BPM.` : "Sigue marcando el pulso al menos tres veces.");
  };
  const listening = mic.state === "opening" ? "Abriendo el micrófono…" : "Toca al menos cinco pulsos regulares. El audio se analiza aquí y se descarta.";
  const help = shared && !ear.bpm ? "El atril ya escucha. Toca varios pulsos regulares." : "Marca el pulso con el dedo o toca para que el micro lo mida.";
  return { measuring, shared, tempo, tap, detect, help: measuring ? listening : message || MIC_PROBLEMS[mic.problem] || help };
}
