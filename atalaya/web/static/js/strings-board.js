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
});
