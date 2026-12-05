# Aplicație IoT MQTT — Monitorizarea gradului de irigare și efectuarea irigării pentru o cultură de cereale

Proiect software în **Python + Tkinter + Matplotlib + `paho-mqtt`**, conceput pentru o echipă de **4 studenți** (**1 Publisher** + **3 Subscriberi**), cu comunicare **unidirecțională** prin protocolul MQTT în rețea locală (LAN) sau pe un singur laptop pentru testare.

---

## Arhitectură și împărțirea pe cei 4 studenți

```text
  [Student 1: Publisher]                 [Broker MQTT :1883]              [Cei 3 Subscriberi]
  student1_publisher_senzori.py  ──PUB──▶  broker_local.py   ──SUB──▶  student2_sub_irigare.py   (Student 2)
                                           (sau Mosquitto)   ──SUB──▶  student3_sub_monitor.py   (Student 3)
                                                             ──SUB──▶  student4_sub_istoric.py   (Student 4)
```

1. **Student 1 — Publisher (`student1_publisher_senzori.py`)**:
   - Simulează stația de senzori din câmpul de cereale (`Parcela A/B/C`, `Grau/Porumb/Orz/Ovaz`).
   - Permite setarea în GUI a umidității solului, temperaturii aerului, precipitațiilor, nivelului rezervorului, intervalului de transmisie (manual/automat), QoS (0/1) și simulării variației naturale a solului.
2. **Student 2 — Subscriber 1 (`student2_sub_irigare.py`) — Efectuarea irigării**:
   - Se abonează la telemetrie și permite configurarea filtrelor (parcelă/cultură), a pragurilor cu histerezis (pornire/oprire), debitului pompei și modului (`Automat` / `Manual`).
   - Afișează starea pompei și electrovalvei, volumul de apă livrat (L) și jurnalul comenzilor.
3. **Student 3 — Subscriber 2 (`student3_sub_monitor.py`) — Monitorizarea gradului de irigare & alerte**:
   - Configurează praguri agronomice (secetă critică, optim, exces, caniculă) și filtre de afișare.
   - Afișează carduri live per parcelă cu indice de stres hidric (0–100), diagnostic colorat și flux de alerte.
4. **Student 4 — Subscriber 3 (`student4_sub_istoric.py`) — Istoric, grafice & raportare CSV**:
   - Configurează filtre (parcelă, cultură, ultimele N citiri, metrică afișată, prag de referință).
   - Afișează grafic `matplotlib` în timp real, statistici Min/Med/Max, tabel cu citirile și export în format CSV.

---

## Instalare dependențe

```powershell
pip install -r requirements.txt
```

---

## Rulare pe un singur laptop (testare rapidă)

**Varianta 1 — Lansare automată (1 singur terminal):**
```powershell
python porneste_tot_local.py
```

**Varianta 2 — Lansare separată (5 terminale):**

1. **Brokerul MQTT local** (dacă nu aveți Mosquitto instalat):
   ```powershell
   python broker_local.py
   ```
2. **Student 1 (Publisher)**:
   ```powershell
   python student1_publisher_senzori.py
   ```
3. **Student 2 (Subscriber Irigare)**:
   ```powershell
   python student2_sub_irigare.py
   ```
4. **Student 3 (Subscriber Monitor & Alerte)**:
   ```powershell
   python student3_sub_monitor.py
   ```
5. **Student 4 (Subscriber Istoric & Grafice)**:
   ```powershell
   python student4_sub_istoric.py
   ```

În fiecare fereastră apăsați **Conecteaza** (implicit `127.0.0.1`, port `1883`), apoi din fereastra Student 1 trimiteți citiri manual sau porniți transmisia automată.

---

## Rulare pe 4 laptopuri în rețea locală (LAN)

1. Pe **Laptopul 1** (gazda brokerului):
   - Porniți `python broker_local.py --host 0.0.0.0 --port 1883` (sau serviciul **Mosquitto** configurat cu `listener 1883` și `allow_anonymous true`).
   - Aflați IP-ul laptopului în LAN cu `ipconfig` (ex: `192.168.1.42`) și permiteți portul TCP `1883` în Windows Defender Firewall.
2. Pe toate cele **4 laptopuri**:
   - Fiecare student pornește scriptul propriu (`student1_...` .. `student4_...`).
   - În câmpul **IP Broker**, toți introduc IP-ul Laptopului 1 (`192.168.1.42`), port `1883`, și apasă **Conecteaza**.

---

## Verificare automată

```powershell
python -m unittest discover -s tests -v
```
