# shutApp TV

shutApp gira sul Raspberry Pi e mette in **muto** le TV LG durante la **pubblicità** di Netflix, Prime Video, Disney+ e dei canali TV. Guarda le TV attraverso la rete di casa: non serve collegare niente.

- **Netflix:** riconosce la scritta "Pubblicità" con la barretta arancione in alto a destra.
- **Prime Video:** riconosce la pillola grigia "Ad 0:31" in alto a destra.
- **Disney+:** riconosce "Pubblicità | 0:26" con la barretta che si riempie, in alto a destra.
- **Canali TV** (sperimentale): impara il logo di ogni canale; quando il logo sparisce, è pubblicità.
- Facoltativo: schermo nero o scuro durante gli spot, messaggio sulla TV, volume basso invece del muto.
- Più TV insieme, ognuna per conto suo.
- Pagina web per vedere cosa succede e abbinare le TV: `http://IP-del-Pi:8091`.

> L'app Android ADdio resta com'è: shutApp sostituisce solo la sua parte TV. Se sul telefono il "Guardiano TV" di ADdio è attivo, spegnilo, così non ci sono due programmi che comandano la stessa TV.

## Cosa serve

| Cosa | Note |
| --- | --- |
| Raspberry Pi acceso e collegato alla rete di casa | Provato per Raspbian 11 (bullseye) con Python 3.9 |
| TV LG con webOS, accese e nella stessa rete | Su ogni TV: Impostazioni → Generale → Dispositivi → **LG Connect Apps** attivo (il nome può cambiare un po' secondo il modello) |
| Il PC Windows con la cartella del progetto | Per copiare i file sul Pi |

## 1. Copiare shutApp sul Raspberry Pi

1. Sul PC apri **PowerShell** (tasto Windows, scrivi "PowerShell", Invio).
2. Copia il pacchetto sul Pi. Sostituisci `rpi.local` con l'indirizzo del Pi se non funziona (lo vedi sul Pi con il comando `hostname -I`):

   ```powershell
   scp C:\Projects\CLAUDE\shut-app\dist\shutapp-tv.tar.gz simone@rpi.local:~
   ```

   La prima volta ti chiede se ti fidi del Pi: scrivi `yes`. Poi scrivi la password dell'utente `simone` del Pi.
3. Entra nel Pi dallo stesso PowerShell:

   ```powershell
   ssh simone@rpi.local
   ```

## 2. Installare

Sul Pi (dopo il passo 1.3 sei già nel suo terminale) scrivi uno alla volta:

```bash
tar xzf shutapp-tv.tar.gz
cd shutapp-tv
sudo bash install.sh
```

Lo script:

- installa la libreria Pillow, se manca;
- crea l'utente di sistema `shutapp`;
- copia shutApp in `/opt/shutapp-tv`;
- lo fa partire da solo a ogni accensione del Pi.

Alla fine scrive l'indirizzo della pagina web, ad esempio `http://192.168.1.10:8091`.

Se la porta 8091 è già occupata da un altro programma, lo script si ferma senza toccare niente e ti dice come cambiarla.

### Facoltativo: provare i test sul Pi

Per controllare che tutto funzioni anche con il Python del Pi. Ci vogliono alcuni minuti, perché il Pi 3 è lento:

```bash
python3 -m unittest discover -s tests
```

Alla fine deve comparire `OK`.

## 3. Abbinare le TV

Basta farlo una volta per TV.

1. Accendi la TV.
2. Dal telefono o dal PC apri la pagina web di shutApp (`http://IP-del-Pi:8091`).
3. In **Aggiungi una TV** premi **Cerca TV**.
4. Accanto alla TV premi **Abbina**: sulla TV compare un PIN di 8 cifre.
5. Scrivi il PIN nella pagina e premi **Conferma**.

Ripeti per l'altra TV. In alternativa, da terminale sul Pi:

```bash
shutapp-tv discover
shutapp-tv pair 192.168.1.222 --name Salotto
```

## 4. Usarlo

Non devi fare niente: shutApp controlla le TV da solo. Nella pagina web vedi per ogni TV:

| Stato | Significato |
| --- | --- |
| **Netflix** / **Prime Video** / **Disney+** / **Programma** (verde) | Tutto normale |
| **Pubblicità** (rosso) | shutApp ha messo il muto |
| **Imparo il logo** (blu) | Canale nuovo: per circa un minuto guarda il logo, senza mettere il muto |
| **In attesa** (grigio) | La TV mostra un'altra app (es. YouTube) |
| **Non raggiungibile** (giallo) | TV spenta o rete giù: riprova da solo |
| **Abbinamento da rifare** (giallo) | La TV non riconosce più shutApp: premi **Abbina di nuovo** |

### Opzioni

Valgono per tutte le TV. Ogni TV può avere le sue: apri "Opzioni" nella scheda della TV.

| Opzione | Cosa fa |
| --- | --- |
| Netflix | Muto durante la pubblicità di Netflix |
| Prime Video | Muto durante la pubblicità di Prime Video |
| Disney+ | Muto durante la pubblicità di Disney+ |
| Canali TV: logo | Muto quando sparisce il logo del canale (sperimentale) |
| Canali TV: scritte | Muto quando negli angoli compare "Pubblicità", "Promo" o simili (sperimentale, spenta all'inizio). Il muto resta per alcuni secondi dopo l'ultima scritta vista (25 all'inizio, si cambia sotto la casella). Gli spot senza scritta restano con l'audio |
| Schermo durante gli spot | Barra con tre scelte. **Normale**: lo schermo resta com'è. **Nero**: spegne il pannello, la TV resta accesa e audio e programma continuano. **Scuro** (solo Netflix, Prime, Disney+): abbassa luce e contrasto, l'immagine si intravede ancora; vedi sotto |
| Messaggio a inizio spot | Mostra sulla TV "🔇 shutApp: pubblicità in muto" |
| Messaggio a fine spot | Mostra sulla TV "🔊 shutApp: fine pubblicità" |
| Volume basso invece del muto | Abbassa il volume (livello a scelta) e a fine spot lo rimette com'era |

shutApp toglie solo il muto che ha messo lui. Se metti tu il muto col telecomando, lo lascia com'è. Lo stesso vale per il volume: se lo cambi durante lo spot, non lo tocca.

### Loghi dei canali

- shutApp ricorda fino a **3 loghi per canale**, utile per i loghi speciali di Natale o degli eventi sportivi.
- A ogni cambio canale ricontrolla il logo per circa un minuto e lo aggiorna se è cambiato.
- Se uno "spot" dura più di 8 minuti, shutApp pensa che il logo sia cambiato: toglie il muto e lo reimpara.
- Se un canale si comporta male, nella scheda della TV premi **Reimpara questo canale**.

### Scritte di pubblicità

Su alcuni canali il logo resta anche durante gli spot (es. Cartoonito, Frisbee), ma compaiono delle scritte: Frisbee mostra **"PUBBLICITÀ"** in alto a destra all'inizio di ogni spot e **"Promo"** durante le sue autopromozioni. Con l'opzione "Canali TV: scritte" shutApp legge gli angoli dello schermo con **Tesseract** (lo installa `install.sh`).

- Parole cercate: pubblicità, promo (anche promozione, promozionale), telepromozione, pubbliredazionale, televendita. Vanno bene anche se lette con una lettera sbagliata.
- Per cambiarle, aggiungi in `/etc/shutapp-tv/config.json` una riga come `"ad_words": ["pubblicita", "promo", "acquisti"]` (una parola per voce, senza accenti). Vale per tutte le TV.
- Il muto resta finché vede una scritta e per i secondi scelti dopo l'ultima: così copre anche gli spot che seguono, dove la scritta compare solo all'inizio.
- Con questa opzione attiva shutApp guarda lo schermo circa **ogni secondo**, perché su alcuni canali la scritta dura solo 2 secondi. Il logo si controlla comunque ogni 2,5 secondi, come prima.

### Schermo scuro

Netflix, Prime Video e Disney+ scrivono in alto a destra quanto manca alla fine della pubblicità ("Pubblicità 09", "Ad 0:18", "Pubblicità | 0:26"). Con **Scuro** in "Schermo durante gli spot" shutApp:

1. a inizio spot mette il muto e legge quel tempo (con **Tesseract**) due volte, a 1,5 secondi di distanza, per essere sicuro di averlo letto bene;
2. porta la retroilluminazione a 0, e luminosità e contrasto ai valori scelti sotto la barra (all'inizio luminosità 25 e contrasto 15; da 0 a 100, più basso = più scuro);
3. aspetta la fine del conto alla rovescia **senza guardare lo schermo**: con il contrasto basso anche gli screenshot diventano scuri e i riconoscitori non funzionerebbero. Controlla solo, ogni 2 secondi, che tu sia ancora nella stessa app; se esci, rimette subito tutto;
4. alla fine rimette luce e contrasto com'erano e ricontrolla: se c'è un altro spot rilegge il tempo e riscurisce, altrimenti toglie il muto.

Se il tempo non si legge, o mancano meno di 5 secondi, resta il solo muto. I valori di prima si salvano in `/var/lib/shutapp-tv/<id-tv>/picture.json`: se il Pi si spegne mentre lo schermo è scuro, li rimette appena ritrova la TV. Sui canali TV lo schermo scuro non si usa (non c'è un conto alla rovescia).

### Screenshot per insegnare nuove pubblicità

Per i canali dove il logo resta durante gli spot (es. Cartoonito) e per Prime Video e Disney+:

1. Nella scheda della TV premi **📸 Pubblicità** durante uno spot. Fallo più volte, su spot diversi.
2. Premi **📸 Programma** durante il film o il programma.
3. In fondo alla pagina, nella sezione **Screenshot**, premi **Scarica tutti (zip)** e manda il file.

shutApp tiene al massimo 300 screenshot: oltre, cancella i più vecchi.

## Comandi da terminale (sul Pi)

| Comando | Cosa fa |
| --- | --- |
| `shutapp-tv status` | Stato di ogni TV |
| `shutapp-tv list` | TV abbinate |
| `shutapp-tv discover` | Cerca le TV nella rete |
| `shutapp-tv pair <ip> --name <nome>` | Abbina una TV (chiede il PIN) |
| `shutapp-tv remove <ip>` | Toglie una TV |
| `shutapp-tv forget-logos [ip]` | Dimentica i loghi imparati (di una TV o di tutte) |
| `shutapp-tv options` | Mostra le opzioni comuni |
| `shutapp-tv options blank=sì` | Cambia un'opzione (sì/no) |
| `shutapp-tv options --tv <ip> blank=no` | Cambia un'opzione solo per una TV |
| `shutapp-tv screenshot <ip> pubblicita` | Salva uno screenshot della TV (anche `programma` o `altro`) |
| `shutapp-tv prova-luce <ip>` | Prova: abbassa la luminosità dello schermo per 10 secondi e poi la rimette |
| `sudo systemctl restart shutapp-tv` | Riavvia shutApp |
| `journalctl -u shutapp-tv -f` | Registro in diretta (Ctrl+C per uscire) |

## Aggiornare

Ripeti i passi 1 e 2 con il pacchetto nuovo. Le TV abbinate, le opzioni e i loghi restano.

## Disinstallare

Dentro la cartella `shutapp-tv` sul Pi:

```bash
sudo bash uninstall.sh
```

Così tiene TV abbinate e loghi, per un'eventuale reinstallazione. Per cancellare anche quelli:

```bash
sudo bash uninstall.sh --tutto
```

## Se qualcosa non va

| Problema | Cosa fare |
| --- | --- |
| "Cerca TV" non trova niente | TV accesa? Stessa rete del Pi? **LG Connect Apps** attivo sulla TV? |
| La TV resta "Non raggiungibile" | Accendi la TV. Se ha cambiato indirizzo, shutApp la ritrova da solo entro 5 minuti |
| "Abbinamento da rifare" | Premi **Abbina di nuovo** e scrivi il PIN |
| Il muto non si toglie su un canale | Premi **Reimpara questo canale**; se succede spesso, spegni l'opzione "Canali TV: logo" |
| Nella scheda della TV compare "scritte: Tesseract non installato" | Sul Pi: `sudo apt install tesseract-ocr` |
| Col muto per le scritte, il programma riparte muto troppo a lungo | Abbassa i "secondi di muto dopo l'ultima scritta" |
| Con lo schermo scuro c'è solo il muto | Il tempo dello spot non si legge: premi **📸 Pubblicità** durante lo spot e manda lo screenshot. Controlla anche che Tesseract sia installato |
| La TV è rimasta scura | Riavvia shutApp (`sudo systemctl restart shutapp-tv`): rimette i valori salvati. Altrimenti sistema luce e contrasto dal menu della TV |
| La pagina non si apre | Sul Pi: `sudo systemctl status shutapp-tv` e `journalctl -u shutapp-tv -n 50` |

## Dove sono i file

| Percorso | Contenuto |
| --- | --- |
| `/opt/shutapp-tv/` | Il programma |
| `/etc/shutapp-tv/config.json` | Porta web, opzioni e lista delle TV |
| `/var/lib/shutapp-tv/<id-tv>/` | Chiave di abbinamento e loghi imparati di ogni TV; `picture.json` solo mentre lo schermo è scuro |

## Per chi sviluppa

- Codice in `shutapp_tv/`: `ssap.py` (TV LG), `detectors.py` (riconoscitori), `adtext.py` (scritte di pubblicità e tempo che manca, con Tesseract), `guard.py` (guardiano di una TV), `service.py` (più TV), `store.py` (file), `web.py` e `static/index.html` (pagina), `cli.py` (comandi).
- Test: `python -m unittest discover -s tests`.
- Sul PC si può provare senza installare: imposta le variabili `SHUTAPP_CONFIG` e `SHUTAPP_DATA` su una cartella di prova e usa `python run.py <comando>`.
- Il pacchetto per il Pi si rifà da PowerShell, nella cartella del progetto, con:

  ```powershell
  powershell -ExecutionPolicy Bypass -File .\pacchetto.ps1
  ```

- Storia e decisioni del progetto: `HANDOFF.md`.
- La cartella `shutapp_music/` è un progetto a parte: l'app Android **shutApp Music** (ex ADdio) che silenzia le pubblicità di Spotify sul telefono. Non serve al Raspberry Pi e non entra nel pacchetto. Si apre in Android Studio con **File → Open → `shutapp_music`** (progetto Gradle) e si installa sul telefono con il pulsante ▶ Run.
