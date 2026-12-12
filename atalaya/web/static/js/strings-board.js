// Strings for the boards the AI composes (board.js), kept apart from i18n.js.

import { addStrings } from "./i18n.js";

addStrings("es", {
  "board.as_of": "Datos del {date}, buscados por la IA",
  "board.by_ai": "Buscado por la IA",
  "board.waiting": "La IA está mirando la pantalla y buscando la clasificación. Puede tardar un minuto.",
  "board.no_ai": "Para buscarla hace falta la clave de OpenAI del asistente.",
  "board.unavailable": "La IA no ha podido buscarla ahora. Prueba otra vez en un rato.",
  "board.no_board": "La IA no ha encontrado una clasificación fiable de este juego.",
  "board.limit": "El asistente ha llegado a su límite por ahora. Prueba más tarde.",
  "board.seen": "En pantalla: {seen}",
  "board.unsure": "La IA no está segura de lo que se ve: {seen}",
  "board.nothing_playing": "El PC no está reproduciendo nada ahora.",
  "board.today.waiting": "La IA está mirando qué se ve y buscando su contexto, sin destripar nada. Puede tardar un minuto.",
  "board.rewrite": "Volver a escribir",
  "board.nothing_on": "Ahora no se ve nada: aquí van solo los partidos de hoy.",
  "board.no_summary": "La IA no ha podido resumir lo que se ve ahora. Prueba a volver a escribirlo.",
  "board.no_today": "No se ve nada ahora y hoy no se juega nada de lo que sigues.",
});

addStrings("en", {
  "board.as_of": "Data from {date}, looked up by the AI",
  "board.by_ai": "Looked up by the AI",
  "board.waiting": "The AI is looking at the screen and the standings. It may take a minute.",
  "board.no_ai": "Looking it up needs the assistant's OpenAI key.",
  "board.unavailable": "The AI could not look it up now. Try again in a while.",
  "board.no_board": "The AI found no reliable standings for this game.",
  "board.limit": "The assistant has reached its limit for now. Try again later.",
  "board.seen": "On screen: {seen}",
  "board.unsure": "The AI is not sure what is on screen: {seen}",
  "board.nothing_playing": "The PC is not playing anything now.",
  "board.today.waiting": "The AI is looking at what is on and its context, without spoilers. It may take a minute.",
  "board.rewrite": "Write it again",
  "board.nothing_on": "Nothing is on now: here are just today's matches.",
  "board.no_summary": "The AI could not sum up what is on now. Try writing it again.",
  "board.no_today": "Nothing is on now and nothing you follow is played today.",
});
