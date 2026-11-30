# Rohde & Schwarz RTB2004 – 4-kanavainen CLI & Automaatio

![Python](https://img.shields.io/badge/Python-3.8%2B-blue)
![Laite](https://img.shields.io/badge/Oskilloskooppi-R%26S%20RTB2004-0088ce)
![Liitäntä](https://img.shields.io/badge/Liit%C3%A4nt%C3%A4-USBTMC%20%7C%20VISA%20%7C%20VCP%20%7C%20LAN-green)

Python-pohjainen 4-kanavainen komentoriviohjain (`./rtb`) ja SCPI-automaatiokirjasto **Rohde & Schwarz RTB2004** -digitaalioskilloskoopille. Suunniteltu korvaamaan etupaneelin monimutkaiset valikot selkeillä komennoilla, ihmisluettavilla yksiköillä (`500mV`, `2ms`, `10x`), valmiilla preseteillä ja automaattisella ruudunkaappauksella.

---

## Keskeiset ominaisuudet

- **4-kanavainen tilannekuva (`./rtb status`):** Värikoodattu (CH1 keltainen, CH2 vihreä, CH3 oranssi, CH4 sininen) kooste kanavista, aika-akselista ja triggeristä yhdellä silmäyksellä.
- **Preset-järjestelmä (`./rtb preset`):** Yleiskäyttöiset elektroniikkapresetit (`audio`, `ripple`, `power-rail`, `logic3v3`, `logic5v`), projektikohtaiset presetit (`presets/projects/piezo_eq/`) sekä omien asetusten tallennus (`preset save`).
- **Automaattinen kuvakaappaus (`./rtb shot` / `--shot`):** Tallentaa skoopin ruudun aikaleimalla ja kuvaavalla nimellä, yksittäisen liipaisun jälkeen (`--after-single`) tai määräajoin (`--interval`).
- **Monikanavaiset mittaukset & vahvistuslaskuri (`./rtb measure`):** Mittaa kaikki aktiiviset kanavat kerralla, tukee reaaliaikaista seurantaa (`--watch`) ja kahden kanavan dB-vahvistusta (`--gain 1 2`).
- **Synkronoitu aaltomuotokaappaus & FFT (`./rtb capture`):** Tallentaa 1–4 kanavan raakadatan CSV-tiedostoksi ja piirtää selkeän monikanavakuvaajan automaattisella aikayksiköllä (`ns`/`µs`/`ms`/`s`) sekä halutessa FFT-spektrin (`--fft`).
- **Yhden komennon labraraportti (`./rtb report`):** Luo aikaleimatun kansion, jossa on ruudunkaappaus, aaltomuoto (CSV + PNG), JSON-mittaukset ja valmis Markdown-yhteenveto.
- **Interaktiivinen tila (`./rtb shell`):** Pitää USB/LAN-yhteyden auki nopeaa työpöytätyöskentelyä varten.

---

## Käyttöönotto

### 1. Oskilloskoopin USB-tilan asetus

Vaihda skoopin USB-tila pois MTP-tilasta:

1. Paina etupaneelista **[SETUP]** -> **[Interface]** -> **[USB]** -> **[Parameter]**.
2. Valitse **USB TMC** *(suositus)* tai **USB VCP** (`/dev/ttyACM0`).

*(Vaihtoehtoisesti voit ohjata skooppia myös lähiverkon yli antamalla `--host <IP>`.)*

### 2. Linuxin udev-sääntö USB TMC -tilalle

Jos `/dev/usbtmc0` antaa `Permission denied` -virheen:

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
chmod +x rtb run.sh
./run.sh test
```

Ensimmäinen `./rtb`- tai `./run.sh`-ajo luo `venv/`-virtuaaliympäristön ja asentaa riippuvuudet ([requirements.txt](file:///home/jouni/Desktop/oskiloskooppi/requirements.txt)) automaattisesti.

---

## CLI-pikakäyttöohje (`./rtb`)

### Tilannekuva ja perusohjaus
```bash
./rtb status                                       # 4 kanavan tilataulukko
./rtb auto                                         # Autoset
./rtb run  |  ./rtb stop  |  ./rtb single          # Kaappaustilan ohjaus
./rtb ch 1 --on --scale 500mV --coupling ac --probe 10x --label "IN"
./rtb ch 3 4 --off                                 # Sammuta kanavat 3 ja 4
./rtb time 500us                                   # Aika-akseli 500 us/div
./rtb trig ch1 1.65V rising --mode normal          # Reunalaukaisu
```

### Presetit (yleiset + projektikohtaiset + omat)
```bash
./rtb preset list                                  # Listaa kaikki presetit
./rtb preset show piezo-chain                      # Näytä asetukset ja koepisteohje (ilman skooppia)
./rtb preset load piezo-chain                      # Lataa asetukset skoopille
./rtb preset save oma_testi --desc "Oma kytkentä"  # Tallenna skoopin nykytila presets/custom/-kansioon
```

### Automaattinen kuvakaappaus
```bash
./rtb shot "tilt_eq_1khz"                          # -> screenshots/YYYYMMDD_HHMMSS_tilt_eq_1khz.png
./rtb shot "clip_pulssi" --after-single            # Odottaa SINGLE-liipaisua ja ottaa heti kuvan
./rtb shot "drift" --interval 10s --count 6        # 6 kuvaa 10 s välein
./rtb shot "raportti" --dir /polku/kansioon        # Tallenna haluttuun kansioon
```

### Mittaukset, aaltomuodot ja raportit
```bash
./rtb measure                                      # Mittaa kaikki aktiiviset kanavat
./rtb measure --gain 1 2 --shot "eq_1khz"          # Mittaus + CH2/CH1 vahvistus (x ja dB) + kuva
./rtb measure --watch                              # Reaaliaikainen mittaristo terminaaliin
./rtb capture "preamp" --single --fft --shot       # Monikanava CSV + PNG (FFT) + ruutukuva
./rtb report "virtalahde_kuormassa" --fft          # Täydellinen raporttikansio (Markdown + kuvat + CSV)
./rtb shell                                        # Interaktiivinen rtb>-istunto
```

---

## Projektin rakenne

```text
rtb2004-automaatio/
├── rtb                   # CLI-pikakäynnistin (./rtb ...)
├── rtb_cli.py            # 4-kanavainen komentoriviohjain ja yksikköparseri
├── scope_controller.py   # RTB2004-ohjainluokka (USBTMC, PyVISA, VCP, LAN)
├── presets/
│   ├── builtin/          # Yleiset presetit (audio, ripple, power-rail, logic3v3, logic5v)
│   ├── projects/
│   │   └── piezo_eq/     # Piezo EQ -projektin presetit (piezo-power/chain/eq/clip/amp)
│   └── custom/           # Käyttäjän `./rtb preset save` -presetit
├── test_connection.py    # USB-tilan ja SCPI-yhteyden diagnostiikka
├── run.sh                # Yhteensopiva komentotiedosto (./run.sh test / ...)
├── requirements.txt      # Python-riippuvuudet
├── data/                 # Kaapatut aaltomuodot (git-ohitettu)
├── screenshots/          # Ruudunkaappaukset (git-ohitettu)
└── reports/              # Generoidut labraraportit (git-ohitettu)
```

---

## Käyttö Python-kirjastona

```python
from scope_controller import RTB2004

with RTB2004() as scope:
    print("Laite:", scope.get_id())
    scope.configure_timebase(scale=500e-6)
    scope.configure_channel(1, scale=0.5, coupling="AC", probe=10, bandwidth="B20", label="IN")
    scope.configure_trigger(source="CHAN1", mode="AUTO", level=0.0, slope="POS")

    meas = scope.measure_channel(1)
    print("CH1 Vpp:", meas["PEAK"], "Freq:", meas["FREQ"])

    scope.get_screenshot("screenshots/mittaus_1.png")
    scope.get_waveforms(channels=[1], save_csv="data/m1.csv", save_plot="data/m1.png", fft=True)
```

---

## Vianmääritys

- **Laite näkyy `lsusb`-listauksessa (`0aad:01d7`), mutta yhteys ei toimi:**
  Tarkista, ettei oskilloskooppi ole MTP-tilassa. Vaihda USB-tilaksi **USB TMC** tai **USB VCP** ja aja `./run.sh test`.
- **`Permission denied` laitteessa `/dev/usbtmc0`:**
  Lisää yllä mainittu `99-usbtmc.rules` udev-sääntö tai vaihda skooppi **USB VCP** -tilaan.
- **`Permission denied` sarjaportissa `/dev/ttyACM0`:**
  Lisää käyttäjäsi `dialout`-ryhmään (`sudo usermod -aG dialout $USER`) ja kirjaudu ulos ja takaisin sisään.
