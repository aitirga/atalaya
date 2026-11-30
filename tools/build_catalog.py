"""Write atalaya/web/static/data/releases.json from the table below.

The table is a snapshot of the "New integrations" section of the Home Assistant
release notes. To add a release, append a block and run `just catalog`.
"""

from __future__ import annotations

import json
from pathlib import Path

SOURCE = "https://www.home-assistant.io/blog/categories/release-notes/"
CHECKED = "2026-11-30"
OUTPUT = Path(__file__).resolve().parent.parent / "atalaya" / "web" / "static" / "data" / "releases.json"

# version, date, title, slug of the blog post, then rows of: domain | name | español | English
RELEASES = [
    (
        "2026.11",
        "2026-11-04",
        "A lot in store!",
        "2026/11/04/release-202611",
        """
abrp | A Better Routeplanner | Carga, autonomía y batería del vehículo | Vehicle charge, range and battery sensors
aerosmart | aerosmart | Ventilación y bomba de calor por Modbus | Ventilation and heat pump over Modbus
alpha_bidet_infrared | Alpha Bidet Infrared | Asiento bidé por emisor infrarrojo | Bidet seat through an IR emitter
any_list | AnyList | Listas de la compra como listas de tareas | Shopping lists as to-do lists
bluetti_modbus | BLUETTI Modbus | Estaciones de energía por Modbus TCP local | Power stations over local Modbus TCP
bosch_smart_camera | Bosch Smart Camera | Conexión de la cuenta de cámaras Bosch | Bosch camera account connection
chirpstack | ChirpStack | Servidor de red LoRaWAN ChirpStack | ChirpStack LoRaWAN network server
debug_console | Debug console | Consola Python para desarrolladores | Python console for developers
ecosmart | ecosmart | Precios mayoristas de electricidad (NZ) | Wholesale electricity prices (NZ)
engie_be | ENGIE Belgium | Precios de luz y gas en Bélgica | Electricity and gas prices in Belgium
flic_button | Flic | Botones Flic 2, Duo y Twist por Bluetooth | Flic 2, Duo and Twist buttons over Bluetooth
foreca | Foreca | Previsión meteorológica de Foreca | Foreca weather forecasts
grandstream_home | Grandstream Home | Control de accesos Grandstream en la red local | Grandstream door access on the LAN
hase_iq | Hase iQ | Estufas de leña HASE, solo lectura | HASE wood stoves, read-only
haven_iaq | HAVEN IAQ | Calidad del aire interior | Indoor air quality monitors
helty_cloud | Helty Flow Cloud | Recuperadores de calor Helty | Helty heat-recovery units
hp_printer | HP Printer | Tinta, tóner y páginas de impresoras HP | HP printer ink, toner and page counts
hydroquebec_peak | Hydro-Québec Peak Events | Avisos de punta de demanda en invierno | Winter peak-demand events
kaco_rs485 | KACO RS485 | Inversores KACO Powador por RS485 | KACO Powador inverters over RS485
libresync | LibreSync | Concentradores de audio LibreSync | LibreSync audio hubs
lorawan | LoRaWAN | Sensores a través de servidores LoRaWAN | Sensors through LoRaWAN network servers
marantz_rs232 | Marantz RS-232 | Receptores Marantz por puerto serie | Marantz receivers over serial
marketplace | Marketplace | Integraciones, tarjetas y temas de la comunidad | Community integrations, cards and themes
mijn_farmad_apotheek | Mijn Farmad Apotheek | Catálogo y pedidos de farmacia (NL) | Pharmacy catalogue and orders (NL)
nature_remo | Nature Remo | Temperatura, humedad y consumo con Remo | Temperature, humidity and energy from Remo
okok_scale | OKOK Scale | Básculas Bluetooth sin la app en la nube | Bluetooth scales without the cloud app
philips_infrared | Philips Infrared | Televisores Philips por infrarrojos | Philips TVs through IR
rainbowminer | RainbowMiner | Monitorización de minería por API local | Mining monitoring over a local API
seafile | Seafile | Tamaño y actividad de bibliotecas Seafile | Seafile library size and activity
sensecap_lorawan | SenseCAP | Sensores SenseCAP por LoRaWAN | SenseCAP sensors over LoRaWAN
silvercrest_infrared | SilverCrest Infrared | Ventiladores SilverCrest por infrarrojos | SilverCrest fans through IR
smartyplants | SmartyPlants | Humedad, luz y salud de las plantas | Plant moisture, light and health
solyx_energy_cloud | Solyx Energy Cloud | Calienta el termo con excedente solar | Heats a boiler with surplus solar
exicom_spin_ble | Spin EV Charger | Cargadores Exicom por Bluetooth | Exicom EV chargers over Bluetooth
steamvr_base_station | SteamVR Base Station | Estaciones base de Valve Index | Valve Index base stations
thethingsnetwork_lorawan | The Things Network | Sensores por TTN o The Things Stack | Sensors through TTN or The Things Stack
xiaomi_weather | Xiaomi Weather | El tiempo en ciudades de China | Weather for cities in mainland China
skoda | Škoda | Datos del vehículo por Škoda Connect | Vehicle data through Škoda Connect
""",
    ),
    (
        "2026.10",
        "2026-10-07",
        "You are here",
        "2026/10/07/release-202610",
        """
axle_energy | Axle Energy | Calendario de eventos de red | Grid event schedule
bitvis | Bitvis Power Hub | Contador inteligente por el puerto HAN | Smart meter data from the HAN port
gree_infrared | Gree Infrared | Aire acondicionado Gree por infrarrojos | Gree air conditioners through IR
indi_allsky | INDI Allsky | Cámara de cielo completo y calidad del cielo | All-sky camera and sky quality
kaco_modbus | KACO Modbus | Inversores KACO por Modbus TCP | KACO inverters over Modbus TCP
my_pv | my-PV | Calentadores AC•THOR y AC ELWA 2 | AC•THOR and AC ELWA 2 heaters
osram_infrared | OSRAM Infrared | Luces RGB OSRAM/LEDVANCE por infrarrojos | OSRAM/LEDVANCE RGB lights through IR
persang_infrared | Persang Infrared | Altavoz Persang por infrarrojos | Persang speaker through IR
solaredge_modbus | SolarEdge Modbus | Inversores SolarEdge por Modbus TCP local | SolarEdge inverters over local Modbus TCP
sunsynk | Sunsynk | Inversor híbrido y batería Sunsynk | Sunsynk hybrid inverter and battery
theben_conexa | Theben Conexa | Pasarela de contador inteligente local | Local smart meter gateway
threema | Threema | Mensajes cifrados por Threema Gateway | Encrypted messages through Threema Gateway
vitesy | Vitesy | Purificador de aire para la nevera | Fridge air purifier
willow | Willow | Sensores de plantas Willow | Willow plant sensors
zonneplan | Zonneplan | Precios de luz y gas en Países Bajos | Dutch electricity and gas prices
""",
    ),
    (
        "2026.9",
        "2026-09-02",
        "There's room on this bus",
        "2026/09/02/release-20269",
        """
besen | Besen | Cargadores Besen por Bluetooth | Besen EV chargers over Bluetooth
collection_image | Collection image | Imagen aleatoria de una carpeta | Random picture from a media folder
flow_it | Flow-it | Ventilación Flow-it: velocidad y modos | Flow-it ventilation: speed and modes
hotspring | Hot Spring | Spas HotSpring en la red local | HotSpring spas on the local network
iseo_argo_ble | ISEO Argo BLE | Cerraduras ISEO Argo por Bluetooth | ISEO Argo smart locks over Bluetooth
librenms | LibreNMS | Estado en línea de equipos monitorizados | Online status of monitored devices
nexblue | NexBlue | Cargadores NexBlue, solo lectura | NexBlue EV chargers, read-only
hortimax | Ridder HortiMaX Pro | Medidas de controladores de invernadero | Greenhouse controller measurements
samsung_exlink | Samsung TV via ExLink | Televisores Samsung por RS-232 | Samsung TVs over RS-232
silla_prism | Silla Prism | Wallbox Silla Prism por MQTT local | Silla Prism wallbox over local MQTT
sofar | Sofar Inverter Modbus | Inversores Sofar por Modbus TCP | Sofar inverters over Modbus TCP
specialized_turbo | Specialized Turbo | Bicicletas eléctricas Specialized por Bluetooth | Specialized e-bikes over Bluetooth
tonewinner | Tonewinner | Procesadores AV por RS-232 | AV processors over RS-232
""",
    ),
    (
        "2026.8",
        "2026-08-05",
        "Approachable by design",
        "2026/08/05/release-20268",
        """
dyson_infrared | Dyson Infrared | Ventiladores Dyson por infrarrojos | Dyson fans through IR
fuelprices_dk | Fuelprices.dk | Precios de combustible en Dinamarca | Danish fuel prices
gatus | Gatus | Estado de cada servicio monitorizado | Status of each monitored endpoint
geosphere_austria_warnings | GeoSphere Austria Warnings | Avisos meteorológicos de Austria | Austrian weather warnings
google_health | Google Health | Pasos, peso y pulso de Google Health y Fitbit | Steps, weight and heart rate from Google Health and Fitbit
harbor | Harbor Sleep | Vigilabebés Harbor en la red local | Harbor baby monitor on the local network
harman_luxury | Harman Luxury Audio | Reproductores Arcam, JBL y Mark Levinson | Arcam, JBL and Mark Levinson streamers
karakeep | Karakeep | Estadísticas de marcadores autoalojados | Self-hosted bookmark statistics
led_infrared | LED Infrared | Luces LED por emisor infrarrojo | LED lights through an IR emitter
litellm | LiteLLM | Proxy LiteLLM como agente de conversación | LiteLLM proxy as a conversation agent
llama_cpp | llama.cpp | Modelos locales como agente de conversación | Local models as a conversation agent
lyngdorf | Lyngdorf | Procesadores y amplificadores Lyngdorf | Lyngdorf processors and amplifiers
midea | Midea | Aires acondicionados y purificadores Midea | Midea air conditioners and purifiers
neopool | NeoPool | Controladores de piscina por Modbus TCP | Pool controllers over Modbus TCP
scorpiontrack | ScorpionTrack | Localización de vehículos ScorpionTrack | ScorpionTrack vehicle tracking
""",
    ),
]


def main() -> None:
    releases = []
    for version, date, title, slug, table in RELEASES:
        integrations = []
        for line in table.strip().splitlines():
            domain, name, es, en = (part.strip() for part in line.split("|"))
            integrations.append({"domain": domain, "name": name, "es": es, "en": en})
        releases.append(
            {
                "version": version,
                "date": date,
                "title": title,
                "url": f"https://www.home-assistant.io/blog/{slug}/",
                "integrations": integrations,
            }
        )
    OUTPUT.parent.mkdir(parents=True, exist_ok=True)
    OUTPUT.write_text(
        json.dumps({"source": SOURCE, "checked": CHECKED, "releases": releases}, ensure_ascii=False, indent=1) + "\n"
    )
    print(f"{OUTPUT.relative_to(OUTPUT.parents[4])}: {sum(len(r['integrations']) for r in releases)} integrations")


if __name__ == "__main__":
    main()
