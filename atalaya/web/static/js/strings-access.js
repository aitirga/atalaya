// Strings for the access from outside (views/access-settings.js), kept apart from i18n.js.

import { addStrings } from "./i18n.js";

addStrings("es", {
  "access.title": "Acceso desde fuera",
  "access.off": "Atalaya solo responde en casa y en la tailnet. Para abrirla en internet, con su certificado y solo a los dispositivos que dejes entrar, pon un nombre en la opción public_host.",
  "access.on": "Abierta en {host}",
  "access.trusted": "certificado válido hasta el {date}",
  "access.pending": "esperando el certificado: comprueba que el router reenvía el puerto 80",
  "access.guest": "Solo alguien de la casa deja entrar dispositivos. Este no se reconoce como de nadie.",
  "access.about": "Un dispositivo nuevo muestra un código al abrir esa dirección. Escríbelo aquí para dejarlo entrar.",
  "access.code": "Código de 6 cifras",
  "access.whose": "¿De quién es?",
  "access.nobody": "De nadie",
  "access.approve": "Dejar entrar",
  "access.approved": "{name} ya puede entrar",
  "access.unknown_code": "Ningún dispositivo muestra ese código",
  "access.devices": "Dispositivos con acceso",
  "access.none": "Todavía no ha entrado ninguno.",
  "access.this": "este",
  "access.seen": "visto {when}",
  "access.revoke": "Quitar el acceso a {name}",
  "access.revoked": "{name} ya no puede entrar",
});

addStrings("en", {
  "access.title": "Access from outside",
  "access.off": "Atalaya only answers at home and on the tailnet. To open it on the internet, with its own certificate and only to the devices you let in, set a name in the public_host option.",
  "access.on": "Open at {host}",
  "access.trusted": "certificate valid until {date}",
  "access.pending": "waiting for the certificate: check that the router forwards port 80",
  "access.guest": "Only somebody of the house lets devices in. This one is not recognised as anybody's.",
  "access.about": "A new device shows a code when it opens that address. Type it here to let it in.",
  "access.code": "6-digit code",
  "access.whose": "Whose is it?",
  "access.nobody": "Nobody's",
  "access.approve": "Let it in",
  "access.approved": "{name} can come in now",
  "access.unknown_code": "No device is showing that code",
  "access.devices": "Devices let in",
  "access.none": "None has come in yet.",
  "access.this": "this one",
  "access.seen": "seen {when}",
  "access.revoke": "Take access away from {name}",
  "access.revoked": "{name} can no longer come in",
});
