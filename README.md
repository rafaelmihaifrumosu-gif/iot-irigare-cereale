# Aplicație IoT MQTT — Monitorizarea gradului de irigare și efectuarea irigării pentru o cultură de cereale

Sistem software distribuit în **Python 3.11+ / 3.13** (**Tkinter + Matplotlib + `paho-mqtt`**), proiectat pentru o echipă de **4 studenți** (**1 Publisher + 3 Subscriberi**), cu dialog **strict unidirecțional** prin protocolul **MQTT 3.1.1** pe laptopuri conectate în rețea locală (LAN) sau pe un singur laptop pentru testare.

---

## 1. Alinierea cu cerința proiectului

- **Dialog unidirecțional prin MQTT:** doar aplicația **Publisher** (`Student 1`) apelează `publish()`. Cei **3 Subscriberi** (`Studenții 2, 3 și 4`) doar primesc mesaje (`subscribe()`) și nu trimit date înapoi către Publisher.
- **Interfață grafică pe ambele părți:**
  - **Publisher-ul** permite configurarea pragurilor de umiditate/caniculă, tipului de cultură și stadiului de maturitate per parcelă, condițiilor meteo (temperatură, precipitații, rezervor), tipului de sol și specificului transmisiei (manual/automat, interval, QoS 0/1).
  - **Fiecare Subscriber** are propriile controale GUI pentru specificul interogării (filtrare după parcelă și cultură, preluare praguri din Publisher sau override local, filtrare alerte, fereastră de eșantionare și metrică pe grafic).
- **Testare flexibilă & broker integrat:** fiecare aplicație include direct în bara de conexiune opțiunea **„Gazduieste broker MQTT local pe acest laptop (0.0.0.0)”** (activă implicit pe **Student 1 – Publisher**, debifată implicit pe **Studenții 2, 3 și 4**). La conectare, dacă portul `1883` este liber, aplicația pornește automat brokerul în fundal pe `0.0.0.0` și afișează IP-ul LAN al laptopului; dacă există deja un broker activ (ex. Mosquitto sau alt student), se conectează la el fără conflict de port. Opțional rămâne disponibil și [src/broker_local.py](src/broker_local.py) standalone.

---

## 2. Arhitectura sistemului

```text
  ┌─────────────────────────────────┐
  │  Student 1 — Publisher          │
  │  student1_publisher_senzori.py  │
  │  • Praguri per parcelă/matur.   │
  │  • Fizică sol + ploaie/rezervor │
  └────────────────┬────────────────┘
                   │ PUBLISH (JSON, QoS 0/1)
                   │ Topic: ferma/cereale/<parcela>/telemetrie
                   ▼
  ┌─────────────────────────────────┐
  │  Broker MQTT (port 1883)        │
  │  broker_local.py sau Mosquitto  │
  └───────┬────────┬────────┬───────┘
          │        │        │  SUBSCRIBE (ferma/cereale/#)
          ▼        ▼        ▼
  ┌──────────┐ ┌──────────┐ ┌──────────┐
  │Student 2 │ │Student 3 │ │Student 4 │
  │ Irigare  │ │ Monitor  │ │ Istoric  │
  │& Valve   │ │& Alerte  │ │& Grafice │
  └──────────┘ └──────────┘ └──────────┘
```

### Structura mesajului JSON publicat

Fiecare mesaj publicat pe `ferma/cereale/parcela_a/telemetrie` conține 17 câmpuri validate în [src/common/mqtt_config.py](src/common/mqtt_config.py):

```json
{
  "timestamp": "2026-12-05 15:20:10",
  "seq": 14,
  "parcel": "Parcela A",
  "crop": "Grau",
  "plant_stage": "Inspicare / Inflorire",
  "soil_type": "Lutos",
  "soil_humidity": 44.0,
  "humidity_threshold_min": 46.0,
  "humidity_threshold_max": 73.0,
  "heat_threshold": 30.0,
  "air_temp": 24.0,
  "rain_mm": 0.0,
  "tank_level": 85.0,
  "flow_rate_lpm": 25.0,
  "irrigation_mode": "Automat",
  "valve_open": true,
  "query_mode": "automat"
}
```

---

## 3. Împărțirea pe cei 4 studenți & modulele aplicației

| Rol | Fișier | Responsabilități principale |
|-----|--------|-----------------------------|
| **Student 1 (Publisher)** | `src/student1_publisher_senzori.py` | Control praguri de la tastatură/slider, memorie independentă per parcelă (cultură + maturitate), buton prag optim automat, simulare fizică sol/ploaie/rezervor, transmisie manuală/auto |
| **Student 2 (Subscriber 1)** | `src/student2_sub_irigare.py` | Controler irigare cu histerezis per parcelă, protecție rezervor gol (`<= 5%`), mod Automat/Manual, preluare praguri din Publisher sau override local, contor apă livrată (litri) |
| **Student 3 (Subscriber 2)** | `src/student3_sub_monitor.py` | Monitorizare live cu 3 carduri colorate (`Parcela A/B/C`), clasificare stare (`CRITIC`, `AVERTIZARE`, `OPTIM`, `EXCES`), indice stres hidric (`0–100`), recomandări agronomice și flux alerte |
| **Student 4 (Subscriber 3)** | `src/student4_sub_istoric.py` | Istoric în `deque(maxlen=600)`, grafic Matplotlib cu interpolare cubică monotonă, linie dinamică de prag, statistici Min/Med/Max, tabel `Treeview` și export CSV |
| **Infrastructură comună** | `src/broker_local.py`, `src/common/`, `src/porneste_tot_local.py` | Broker MQTT 3.1.1 (`asyncio`), schemă JSON, logică testabilă de domeniu, componente UI thread-safe și lansator local |

---

## 4. Matricea agronomică (Plantă × Stadiu de maturitate)

Butonul **„Prag optim automat (planta + maturitate)”** din aplicația Publisher aplică profilul optim calculat de `get_optimal_thresholds(crop, plant_stage)`:

| Cultură | Bază (`Infratire / Crestere`) | `Rasarire` (`+2% / +0%`) | `Inspicare / Inflorire` (`+8% / +8%`, `-2°C`) | `Coacere / Maturitate` (`-10% / -10%`, `+2°C`) |
|---------|-------------------------------|--------------------------|-----------------------------------------------|------------------------------------------------|
| **Grau** | 38% – 65% (canicula 32°C) | 40% – 65% (31°C) | 46% – 73% (30°C) | 28% – 55% (34°C) |
| **Porumb** | 45% – 75% (canicula 34°C) | 47% – 75% (33°C) | 53% – 83% (32°C) | 35% – 65% (36°C) |
| **Orz** | 32% – 60% (canicula 31°C) | 34% – 60% (30°C) | 40% – 68% (29°C) | 22% – 50% (33°C) |
| **Ovaz** | 40% – 68% (canicula 30°C) | 42% – 68% (29°C) | 48% – 76% (28°C) | 30% – 58% (32°C) |

---

## 5. Instalare și rulare

### Varianta 0 — Executabile Windows standalone (direct în rădăcină & GitHub Releases, fără instalare Python)

Executabilele precompilate sunt disponibile direct în rădăcina repository-ului (și în secțiunea **Releases** de pe GitHub), cu broker MQTT integrat în fiecare aplicație:
- `student1_publisher_senzori.exe` — are bifa **„Gazduieste broker MQTT local pe acest laptop (0.0.0.0)”** activată implicit; pe Laptopul 1 pornește automat brokerul și afișează IP-ul LAN direct în interfață (nu mai este nevoie de `broker_local.exe` separat!)
- `student2_sub_irigare.exe`, `student3_sub_monitor.exe`, `student4_sub_istoric.exe` — bifa este debifată implicit; colegii introduc IP-ul afișat pe Laptopul 1 și apasă **Conecteaza**
- `porneste_tot_local.exe` — pornește dintr-un singur click toate cele 4 aplicații pe același laptop (primul student cu bifa activă găzduiește automat brokerul, restul se conectează la `127.0.0.1`)
- `broker_local.exe` — broker standalone opțional (pentru rulare dedicată din terminal sau mod headless)

### Dependențe (pentru rulare din surse `src/*.py`)

```powershell
pip install -r requirements.txt
```

### Varianta A — Rulare rapidă pe un singur laptop (1 comandă)

```powershell
python src/porneste_tot_local.py
```

### Varianta B — Rulare separată din surse (4 terminale)

```powershell
python src/student1_publisher_senzori.py
python src/student2_sub_irigare.py
python src/student3_sub_monitor.py
python src/student4_sub_istoric.py
```
*(Student 1 pornește automat brokerul integrat la conectare; dacă aveți deja Mosquitto pornit pe `:1883`, aplicațiile îl folosesc automat fără conflict de port.)*

### Varianta C — Rulare pe 4 laptopuri în rețea locală (LAN)

1. Pe **Laptopul 1** (**Student 1 – Publisher**):
   - Porniți `student1_publisher_senzori.exe` (sau `.py`). Bifa **„Gazduieste broker MQTT local pe acest laptop (0.0.0.0)”** este deja activată, iar în dreapta apare IP-ul LAN detectat (ex: `192.168.1.42`).
   - La conectare, brokerul pornește automat în fundal pe `0.0.0.0:1883` (permiteți accesul în Windows Defender Firewall dacă vi se cere).
2. Pe **Laptopurile 2, 3 și 4** (**Studenții 2, 3 și 4 – Subscriberi**):
   - Lăsați bifa **debifată**, introduceți IP-ul afișat pe Laptopul 1 (`192.168.1.42`) în câmpul **IP Broker**, port `1883`, și apăsați **Conecteaza**.

---

## 6. Documentație și testare automată

- **Prezentare PowerPoint:** [docs/Prezentare_Proiect_Irigare_MQTT.pptx](docs/Prezentare_Proiect_Irigare_MQTT.pptx)
- **Documentație Word:** [docs/Documentatie_Proiect_Irigare_MQTT.docx](docs/Documentatie_Proiect_Irigare_MQTT.docx)
- **Testare automată (13 teste unitare, broker integrat, MQTT end-to-end și smoke-test GUI):**

```powershell
python tests/test_protocol_and_logic.py -v
```
