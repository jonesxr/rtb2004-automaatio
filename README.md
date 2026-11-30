# Rohde & Schwarz RTB2004 – Automaatio ja SCPI-ohjaus

![Python](https://img.shields.io/badge/Python-3.8%2B-blue)
![Laite](https://img.shields.io/badge/Oskilloskooppi-R%26S%20RTB2004-0088ce)
![Liitäntä](https://img.shields.io/badge/Liit%C3%A4nt%C3%A4-USBTMC%20%7C%20VISA%20%7C%20VCP-green)

Python-pohjainen ohjaus- ja automaatiotyökalupaketti **Rohde & Schwarz RTB2004** -digitaalioskilloskoopille. Projekti tarjoaa sekä valmiit komentoriviskriptit yleisimpiin mittauksiin että modulaarisen `RTB2004`-Python-luokan omien mittausautomaatioiden rakentamiseen.

---

## Ominaisuudet

- **Automaattinen laitehaku:** Tukee suoraa Linuxin `/dev/usbtmc*`-laitetiedostoa, PyVISA (`@py`) -USBTMC-yhteyttä sekä USB VCP -virtuaalisarjaporttia (`/dev/ttyACM*`).
- **Ruudunkaappaukset:** Tallentaa oskilloskoopin näytön PNG-kuvana aikaleimalla (`screenshots/`).
- **Automaattiset mittaukset:** Lukee suoraan skoopin mittauspaikoista mm. huippu-huippu-jännitteen (Vpp), taajuuden, RMS-jännitteen ja amplitudin.
- **Aaltomuotojen talteenotto:** Hakee 32-bittisen binäärisen raakadatan (`REAL,32`), tallentaa sen CSV-tiedostoksi ja piirtää kuvaajan (`data/`).
- **Komentoriviapu (`run.sh`):** Luo Python-virtuaaliympäristön automaattisesti ensimmäisellä ajokerralla.

---

## Esivaatimukset

- **Käyttöjärjestelmä:** Linux (testattu Ubuntu/Debian-ympäristössä)
- **Python:** 3.8 tai uudempi (`python3-venv` asennettuna)
- **Laite:** Rohde & Schwarz RTB2004 kytkettynä USB-kaapelilla takapaneelin **USB Device** -porttiin (`0aad:01d7`)

---

## Käyttöönotto

### 1. Oskilloskoopin USB-tilan asetus

Tehdasasetuksena RTB2004 on usein **MTP-tilassa** (tiedonsiirtotila), jolloin SCPI-ohjaus ei toimi. Vaihda USB-tila skoopista:

1. Paina etupaneelista **[SETUP]** (tai kosketa näytön oikean yläkulman yhteysikonia).
2. Valitse **[Interface]** -> **[USB]** -> **[Parameter]**.
3. Valitse jompikumpi:
   - **USB TMC** *(suositus)* – nopein ja luotettavin SCPI-ohjaukseen.
   - **USB VCP** – virtuaalinen sarjaportti (`/dev/ttyACM0`), ei vaadi erillisiä udev-sääntöjä, jos käyttäjä kuuluu `dialout`-ryhmään.

### 2. Linuxin käyttöoikeudet USB TMC -tilalle (udev-sääntö)

Jos käytät **USB TMC** -tilaa ja `/dev/usbtmc0` antaa `Permission denied` -virheen, lisää udev-sääntö:

```bash
echo 'SUBSYSTEM=="usbmisc", KERNEL=="usbtmc*", MODE="0666", GROUP="plugdev"' \
  | sudo tee /etc/udev/rules.d/99-usbtmc.rules
sudo udevadm control --reload-rules
sudo udevadm trigger
```

### 3. Kloonaa ja testaa yhteys

```bash
git clone git@github.com:jonesxr/rtb2004-automaatio.git
cd rtb2004-automaatio
chmod +x run.sh
./run.sh test
```

Ensimmäinen `./run.sh`-ajo luo `venv/`-virtuaaliympäristön ja asentaa tarvittavat riippuvuudet automaattisesti. Halutessasi voit asentaa ne myös käsin:

```bash
python3 -m venv venv
source venv/bin/activate
pip install -r requirements.txt
```

---

## Käyttö komentoriviltä (`run.sh`)

```bash
# Testaa USB-tila, käyttöoikeudet ja SCPI-yhteys (*IDN?)
./run.sh test

# Ota kuvakaappaus ruudulta -> screenshots/scope_YYYYMMDD_HHMMSS.png
./run.sh screenshot

# Lue kanavan 1 automaattimittaukset (Vpp, Taajuus, Vrms, Amplitudi)
./run.sh measure

# Kaappaa kanavan 1 aaltomuoto -> data/waveform_ch1_YYYYMMDD_HHMMSS.{csv,png}
./run.sh waveform

# Aja oma Python-skripti projektin virtuaaliympäristössä
./run.sh oma_skripti.py
```

---

## Käyttö Python-kirjastona

`scope_controller.py` sisältää `RTB2004`-luokan, jolla voit rakentaa omia mittaussekvenssejä:

```python
from scope_controller import RTB2004

# Yhdistää automaattisesti (USBTMC -> PyVISA -> USB VCP)
scope = RTB2004()

try:
    print("Laite:", scope.get_id())

    # Aika-akseli: 1 ms/div
    scope.configure_timebase(scale=1e-3)

    # Kanava 1: 500 mV/div, DC-kytkentä
    scope.configure_channel(channel=1, scale=0.5, offset=0.0, coupling="DC")

    # Liipaisin: CH1, nouseva reuna, 0.0 V, AUTO-tila
    scope.configure_trigger(source="CHAN1", mode="AUTO", level=0.0, slope="POS")

    # Automaattimittaukset
    vpp = scope.measure(slot=1, channel=1, meas_type="PEAK")
    freq = scope.measure(slot=2, channel=1, meas_type="FREQ")
    print(f"Vpp: {vpp} V, Taajuus: {freq} Hz")

    # Kuvakaappaus ja aaltomuoto
    scope.get_screenshot("screenshots/mittaus_1.png")
    times, voltages = scope.get_waveform(
        channel=1,
        save_csv="data/mittaus_1.csv",
        save_plot="data/mittaus_1.png",
    )
finally:
    scope.close()
```

### Tuetut `RTB2004`-metodit

| Metodi | Kuvaus |
| :--- | :--- |
| `get_id()` | Palauttaa laitteen `*IDN?`-tunnisteen |
| `reset()` | Palauttaa tehdasasetukset (`*RST`) |
| `run()` / `stop()` / `single()` | Ohjaa skoopin kaappaustilaa |
| `wait_complete()` | Odottaa edellisen komennon valmistumista (`*OPC?`) |
| `configure_channel(...)` | Asettaa kanavan tilan, asteikon (`V/div`), offsetin ja kytkennän (`AC`/`DC`) |
| `configure_timebase(...)` | Asettaa aika-akselin asteikon (`s/div`) ja viiveen |
| `configure_trigger(...)` | Konfiguroi reunalaukaisun (lähde, tila, taso, reuna) |
| `measure(slot, channel, meas_type)` | Lukee automaattimittauksen (`PEAK`, `FREQ`, `PER`, `RMS`, `MEAN`, `HIGH`, `LOW`, `AMPL`) |
| `get_screenshot(filepath)` | Tallentaa näytön PNG-tiedostoksi (`:HCOP:DATA?`) |
| `get_waveform(channel, save_csv, save_plot)` | Hakee kanavan raakadatan ja tallentaa haluttaessa CSV:n ja PNG-kuvaajan |
| `write(cmd)` / `query(cmd)` / `query_binary(cmd)` | Suora SCPI-komentojen lähetys ja luku |

---

## Projektin rakenne

```text
rtb2004-automaatio/
├── scope_controller.py   # RTB2004-ohjainluokka (USBTMC, PyVISA, VCP)
├── test_connection.py    # USB-tilan ja SCPI-yhteyden diagnostiikka
├── take_screenshot.py    # Ruudunkaappausskripti
├── measure_signals.py    # Kanavan 1 perussuureiden mittaus
├── capture_waveform.py   # Aaltomuodon haku (CSV + PNG-kuvaaja)
├── run.sh                # Komentorivikäynnistin ja venv-hallinta
├── requirements.txt      # Python-riippuvuudet
├── data/                 # Tallennetut aaltomuodot (CSV/PNG, git-ohitettu)
└── screenshots/          # Tallennetut kuvakaappaukset (PNG, git-ohitettu)
```

---

## Vianmääritys

- **Laite näkyy `lsusb`-listauksessa (`0aad:01d7`), mutta yhteys ei toimi:**
  Tarkista, ettei oskilloskooppi ole MTP-tilassa. Vaihda USB-tilaksi **USB TMC** tai **USB VCP** ja aja `./run.sh test` uudelleen.
- **`Permission denied` laitteessa `/dev/usbtmc0`:**
  Lisää yllä mainittu `99-usbtmc.rules` udev-sääntö tai vaihda skooppi **USB VCP** -tilaan.
- **`Permission denied` sarjaportissa `/dev/ttyACM0`:**
  Lisää käyttäjäsi `dialout`-ryhmään (`sudo usermod -aG dialout $USER`) ja kirjaudu ulos ja takaisin sisään.
