# shutApp TV su Raspberry Pi — passaggio di consegne per Claude Code

Nov 28, 2026 · @Simo

## Obiettivo

Portare il "Guardiano TV" di ADdio da un'app Android a un servizio Python su un Raspberry Pi 3 sempre acceso, chiamato **shutApp** (nome deciso dall'utente il 28/11/2026; l'app Android resta ADdio, package `it.adquiet`, e non si tocca). Il servizio deve mettere in muto (e, se richiesto, oscurare) una TV LG webOS 2025 durante le pubblicità di Netflix e dei canali TV, guardando gli screenshot della TV via rete.

**Più TV:** l'utente ha 2 TV LG smart con IP diversi (una terza TV non è smart ed è esclusa). Il servizio gestisce una **lista di TV**, ciascuna con la sua marca (`"brand": "lg"`; per ora solo LG, ma il codice tiene separata la parte specifica della marca per aggiungerne altre in futuro). Ogni TV è controllata in modo indipendente e contemporaneo. Le opzioni (Netflix, canali, schermo nero) hanno un valore comune a tutte le TV, che ogni TV può sovrascrivere. Abbinamento, chiave, stato, loghi imparati e muto messo dal servizio sono tenuti separati per ogni TV.

Consegna attesa da Claude Code:

- un programma Python (`shutapp_tv`) con comando di abbinamento e servizio di controllo;
- unit systemd e script di installazione per Raspberry Pi OS;
- test automatici dei riconoscitori sulle immagini di esempio fornite;
- un README in italiano con i passaggi di installazione per l'utente.

La parte Spotify resta sull'app Android: non va portata.

## Stato attuale

Il Guardiano TV esiste già in Java nell'app Android ADdio 1.5 (package `it.adquiet`), ma non è ancora stato provato in uso reale sulla TV. Il codice di riferimento è nello zip allegato al passaggio di consegne, cartella `adquiet/src/it/adquiet/` (nel progetto ora `shutapp_music/`, senza i file della TV: vedi sotto).

| File Java | Cosa fa | Da portare |
| --- | --- | --- |
| `TvClient.java` | WebSocket TLS minimo, abbinamento PIN, richieste SSAP, trucco luna, download screenshot, ricerca SSDP | Sì |
| `AdDetectors.java` | Riconoscitore Netflix e apprendimento logo dei canali | Sì, identico nelle soglie |
| `TvGuard.java` | Ciclo di controllo, muto, schermo nero, ripristino, riconnessione | Sì |
| `TvLabActivity.java` | Laboratorio di prova usato per le verifiche | Solo come riferimento |
| `AdListenerService.java`, `AltPlayer.java`, `JamendoSource.java`, `Voice.java` | Parte Spotify | No |

L'app si compila senza Gradle con `build.sh` (aapt2, javac, dalvik-exchange, apksigner): non va modificata in questo lavoro.

**Aggiornamento 29/11/2026:** su richiesta dell'utente la cartella `adquiet/` è diventata **`shutapp_music/`**: è il progetto Android per Spotify, **senza la parte TV** (passata a shutApp sul Pi). Tolti `TvClient.java`, `TvGuard.java`, `TvLabActivity.java`, `AdDetectors.java`, la sezione TV della schermata, le chiavi TV in `Prefs` e l'attività nel manifesto. All'avvio del servizio l'app cancella dal telefono le vecchie impostazioni `tv_*` e `logo_*` (IP e chiave della TV, loghi). L'utente ha disinstallato la vecchia app e riparte da zero: nome visibile **"shutApp Music"**, **versione 1.0.0** (versionCode 1); package ancora `it.adquiet`. **Ora è un progetto Gradle** (per aprirlo e installarlo da Android Studio): `shutapp_music/` è il progetto, struttura standard `src/main/{AndroidManifest.xml,java,res}`, `build.gradle.kts` a un solo modulo con plugin Android **9.4.1**, Gradle **9.6.0** (le stesse versioni del progetto whaledrop dell'utente), `compileSdk` 37, `minSdk` 23, `targetSdk` resta 34 (con 35+ servirebbe adattare la schermata all'edge-to-edge), Java 17, nessuna libreria esterna. Namespace e versione spostati dal manifesto a Gradle. `build.sh` tolto. `./gradlew assembleDebug` produce `build/outputs/apk/debug/shutApp Music-debug.apk` (verificato il 29/11/2026, unico avviso: `requestAudioFocus`/`abandonAudioFocus` deprecati, già presenti). Non ancora provato sul telefono.

**Semplificazioni del 29/11/2026 (richieste dall'utente):** tolta la voce (sintesi vocale, `Voice.java`, opzione "solo la voce" e la richiesta del motore TTS nel manifesto) e tolta la scelta delle canzoni dal telefono (playlist locale, `onActivityResult`, chiavi `playlist`/`track_*`). La musica alternativa ora è solo Jamendo: se non c'è un brano pronto, durante la pubblicità c'è solo silenzio (o Spotify abbassato, secondo il metodo). **Icona adattiva Material** (scelta dall'utente tra varie bozze): due crome unite (♫) bianche su sfondo viola sfumato `#7C4DFF → #311B92`; la testa destra ha la stessa forma ovale della sinistra ed è un **divieto di sosta** (contorno bianco, anello e barra rossi `#E53935`, interno bianco; la barra è ritagliata dall'ovale con `clip-path`). Livello monocromatico per le icone a tema (Android 13+: anello pieno con interno trasparente) e PNG per Android 6–7. **Installata dall'utente da Android Studio il 29/11/2026: icona approvata** (il funzionamento su Spotify è ancora da verificare). **Jamendo (30/11/2026):** l'API v3 risponde "success" ma con **zero brani** a qualsiasi filtro (`tags`, `fuzzytags`, `search`) o ordinamento (`order=popularity_*`, `releasedate_desc`); funziona solo l'elenco semplice, fino a circa 600.000 brani di `offset`. `JamendoSource.pickTrack` ora pesca pagine da 200 brani a caso (`include=musicinfo`) e filtra il genere in locale (anche generi vicini: electropop, filmscore, symphonic, rap), fino a 4 tentativi, poi un brano qualsiasi. Simulato contro l'API vera: pop trovato 5 volte su 5 al 1°–2° tentativo. Inoltre l'app legge `headers.status` e mostra il motivo vero quando Jamendo rifiuta (es. Client ID non valido). **Schermata semplificata (2/12/2026, decisa dall'utente):** switch "Attivo" + due metodi: **Regola volume** (livello regolabile) oppure **Musica alternativa** (volume multimediale a zero e brano Jamendo sul canale sveglia; il Client ID compare solo con questo metodo). Tolti attenuazione e "musica + attenua" come scelte. **Android Auto** riconosciuto con `CarConnection` (`androidx.car.app:app:1.7.0`, unica libreria; aggiunge solo una `<queries>` al manifesto, nessun permesso; APK debug da 0,9 a 2,9 MB): con l'auto collegata, qualunque metodo, durante lo spot la pubblicità viene **attenuata** (così è scritto nell'app, su richiesta dell'utente) più volume multimediale a zero; un collegamento a metà spot vale dallo spot successivo. **Da provare in auto.** Se Spotify resta in pausa per più di 2 s durante uno spot, la musica alternativa sfuma e si ferma. **Jamendo sostituito da Audius (2/12/2026, scelta dell'utente):** `AudiusSource.java` usa `https://api.audius.co/v1/tracks/trending?time=allTime&genre=…&app_name=shutAppMusic` (nessuna registrazione né Client ID), brano a caso tra i 100 più ascoltati di sempre del genere, solo brani ascoltabili tra 60 e 600 s, senza ripetere gli ultimi 15; classifica tenuta in memoria 12 ore; audio da `/v1/tracks/{id}/stream` (redirect a una CDN, MP3). La classifica "della settimana" dava brani quasi sconosciuti, quella "di sempre" artisti noti (Skrillex, Zedd, Weezer, Mike Shinoda, Alina Baraz…). Generi MusicBrainz tradotti nei 17 generi Audius (verificati: 76–98 brani utilizzabili ciascuno). Tolti `JamendoSource.java` e il campo Client ID. **Anteprime dalla cronologia (2/12/2026, idea dell'utente):** `SongHistory.java` tiene le ultime 100 canzoni ascoltate su Spotify (file `history.json`, una canzone riascoltata torna in fondo); durante lo spot `AltSource.java` suona l'**anteprima ufficiale di 30 s** (Deezer `api.deezer.com/search`, poi iTunes `itunes.apple.com/search`, senza chiavi) della canzone **meno recente**, che quando parte **esce dalla lista** finché non la si riascolta. Titoli puliti da "- Remastered…", "(feat. …)", primo artista soltanto; il risultato deve essere dello stesso artista (niente cover). Canzone introvabile: tolta, prova la successiva (max 3), poi **Audius come riserva**. Sempre pronti due file, l'attuale e il successivo, così in una pausa con più spot le anteprime si susseguono; un brano pronto a metà spot parte da solo. Simulazione su 10 titoli in stile Spotify: 8 trovati su Deezer (Queen, Dua Lipa, Vasco Rossi, Mahmood, The Weeknd, Måneskin, Luis Fonsi, Radiohead), "Cupido" di Lazza assente da Deezer e iTunes, il titolo inventato scartato; si rigenera con `python shutapp_music/tools/make_icon.py <cartella res> <cartella anteprima>` (serve Pillow). **Cuffie e auto (3/12/2026, deciso dall'utente):** il canale della sveglia esce sempre dall'altoparlante del telefono, quindi con cuffie o Android Auto la canzone non si sentiva. Ora: **solo telefono** come prima (muto/regola volume, oppure volume multimediale a zero + canzone sul canale sveglia); **Android Auto** spot attenuato e, con "Musica alternativa", canzone sul **canale musica** (`USAGE_MEDIA`) senza azzerare il volume multimediale; **cuffie** (`AudioManager.getDevices`: A2DP, con filo, USB, BLE, apparecchi acustici; vale anche per casse e autoradio solo Bluetooth) "Regola volume" come sul telefono, "Musica alternativa" come in auto (spot attenuato + canzone in cuffia). Scartata per ora l'alternativa "spot muto + canzone sul canale accessibilità" (richiede di attivare shutApp come servizio di accessibilità). **Da provare con cuffie e in auto.** *5/12/2026:* l'utente riferisce che con gli auricolari la canzone esce ancora dal telefono (cause possibili: tipo di uscita non riconosciuto, auricolari collegati a pausa già iniziata, APK non reinstallato). Ora le cuffie si riconoscono **escludendo le uscite interne** (altoparlante, capsula, telefonia, submix, FM, bus) invece di elencare quelle esterne; un `AudioDeviceCallback` (e il cambio di Android Auto) rigestisce subito lo spot in corso se cambia l'uscita, con la canzone che riprende dallo stesso punto sul canale giusto; lo Stato mostra "🎧 Cuffie collegate (nome)" oppure "📱 Audio dal telefono", per capire cosa vede l'app. Progetto sotto git dal 29/11/2026 (repository locale in `C:\Projects\CLAUDE\shut-app`, ramo `main`, nessun remoto). Il codice Java originale della parte TV resta negli zip `ADdio-sorgenti.zip` / `ADdio-consegna.zip`.

## Fatti verificati sulla TV dell'utente

Tutti i comandi necessari funzionano sulla TV LG 2025 dell'utente (IP 192.168.1.222), provati con il Laboratorio TV il 28/11/2026.

| Verifica | Risultato |
| --- | --- |
| Abbinamento | Funziona solo con il manifesto **senza firma**: quello firmato viene rifiutato con "blacklisted certificate". Abbinamento con PIN mostrato sulla TV. |
| `getForegroundAppInfo` | `appId` = `netflix` su Netflix, `com.webos.app.livetv` sui canali TV |
| `tv/getCurrentChannel` | Funziona su livetv (es. "46 Cartoonito HD"); errore 500 se l'app in primo piano non è livetv |
| `getCurrentSWInformation` | Errore 401: permesso mancante, non serve |
| Screenshot `tv/executeOneShot` | 960×540 JPEG, 200–800 ms (download compreso) |
| Screenshot su Netflix | Video nero (protetto), ma la scritta "Pubblicità 09" con barretta arancione in alto a destra è visibile |
| Screenshot su canale TV | Immagine completa; logo del canale in alto a destra, semitrasparente |
| Muto `audio/setMute` | Funziona |
| Schermo nero `turnOffScreen` / `turnOnScreen` | Funziona, e lo screenshot funziona anche a schermo spento |

**Dalla prova reale (28/11/2026):** shutApp installato sul Pi (Raspbian 11, Python 3.9.2, Pillow 8.1.2; 92 test passati, analisi di uno screenshot circa 225 ms). **Su Netflix il muto durante la pubblicità funziona.** `prova-luce` sulla 55QNED93A6A (192.168.1.222): `getSystemSettings` legge `backlight` 25, `brightness` 50, `contrast` 100, `pictureMode` eco, `energySaving` off; `setSystemSettings` diretto rifiutato, **il trucco luna funziona** (backlight portato a 0 e rimesso a 25, verificato rileggendo). L'utente tiene la retroilluminazione bassa, quindi a 0 lo schermo si scurisce poco. Con **backlight 0 + contrast 15** (luna, poi rimessi a 25/100 e verificati) lo schermo si scurisce abbastanza per l'utente. **Gli screenshot si scuriscono con il contrasto:** su un canale chiaro luminosità media 102 → 35 (su 255) con backlight 0 + contrast 15, quindi `executeOneShot` cattura l'immagine dopo le regolazioni del quadro. Con quel contrasto i riconoscitori, con le soglie attuali, non funzionerebbero. Non ancora verificato se la sola retroilluminazione cambia gli screenshot (in teoria no). Su **Cartoonito (canale 46) il logo resta anche durante la pubblicità**, quindi il riconoscimento con il logo lì non mette il muto (non sbaglia nel senso pericoloso: non toglie l'audio al programma). Da capire con degli screenshot se c'è un altro segno degli spot su quel canale; intanto la prova dei canali va fatta su un canale dove il logo sparisce davvero.

**Prova dei comandi di lettura dal PC (29/11/2026, TV 192.168.1.222 abbinata anche al PC):** funzionano `api/getServiceList` (16 gruppi: api, audio, config, externalpq, media.controls, media.viewer, pairing, settings, system, system.launcher, system.notifications, timer, tv, user, webapp, weeCustom), `system/getSystemInfo` (modello `55QNED93A6A.CPIDKH`, DVB), `tvpower/power/getPowerState` ("Active"), `com.webos.media/getForegroundAppInfo` (vuoto su livetv), `tv/getChannelCurrentProgramInfo` (titolo, descrizione, inizio/fine dalla guida), `tv/getChannelProgramInfo` (prossimi 7 programmi), `audio/getStatus`, `apiadapter/audio/getSoundOutput`, `tv/getExternalInputList`, `listLaunchPoints`, `listApps`, `tv/getChannelList`; tutti sotto 0,3 s. Il riquadro del PIN resta sulla TV **2 minuti**, poi la TV risponde `403 cancelled`. **Registrazione di 15 minuti su Frisbee (canale 44):** spot dalle 18:11 alle 18:13:42, poi "Curioso come George" (in guida dalle 18:10). I dati della guida **non cambiano durante gli spot** (solo un cambio di `programId` alle 18:22, senza spot): la guida non serve a riconoscere la pubblicità. Anche su Frisbee il **logo resta durante gli spot**; in un fotogramma la scritta "Promo" in alto a destra (autopromozione del canale) e in uno spot "PUBBLICITÀ" messa dall'inserzionista.

Le due immagini di prova (Netflix con pubblicità, Cartoonito durante un programma) sono nello zip in `tests/fixtures/`, ritagliate e riportate a 960×540 da screenshot del telefono: i colori sono vicini ma non identici agli originali.

## Protocollo SSAP

La TV si comanda con JSON su WebSocket TLS alla porta 3001, certificato autofirmato da accettare senza verifica. Implementazione di riferimento: `TvClient.java`; anche i progetti open source [aiowebostv](https://pypi.org/project/aiowebostv/) e [lgtvremote-cli](https://github.com/griches/lgtvremote-cli) (MIT, Python solo libreria standard) usano lo stesso protocollo.

1. **Ricerca TV:** SSDP M-SEARCH su 239.255.255.250:1900 con `ST: urn:lge-com:service:webos-second-screen:1`; l'IP è il mittente della risposta.
2. **Connessione:** TCP a IP:3001, TLS, handshake WebSocket su `/`. I frame del client vanno mascherati; rispondere ai ping.
3. **Primo abbinamento:** messaggio `{"type":"register","id":…,"payload":…}` con `pairingType` = `PIN`, `forcePairing` = true e il manifesto senza firma (permessi del manifesto + permessi della parte firmata, uniti). La TV risponde `pairingType: PIN` e mostra 8 cifre; si invia `ssap://pairing/setPin` con `{"pin":"12345678"}`. La risposta contiene `client-key`, da salvare.
4. **Connessioni successive:** stesso register con `pairingType` = `PROMPT`, `forcePairing` = false e `client-key` salvata; risposta `registered`.
5. **Richieste:** `{"type":"request","id":…,"uri":…,"payload":…}`; la risposta ha lo stesso `id`, `type` = `response` o `error`.

| Endpoint | Payload | Uso |
| --- | --- | --- |
| `ssap://com.webos.applicationManager/getForegroundAppInfo` | — | App in primo piano (`appId`) |
| `ssap://tv/getCurrentChannel` | — | `channelNumber`, `channelName` |
| `ssap://tv/executeOneShot` | — | Restituisce `imageUri`; scaricarlo (http o https autofirmato) dà un JPEG 960×540 |
| `ssap://audio/setMute` | `{"mute": true\|false}` | Muto |
| `ssap://com.webos.service.tvpower/power/turnOffScreen` | — | Schermo nero, audio e programma continuano |
| `ssap://com.webos.service.tvpower/power/turnOnScreen` | — | Riaccende lo schermo |

Il manifesto esatto (elenchi di permessi, firma, serial) è in `TvClient.registrationPayload()` e va copiato tale e quale.

## Riconoscimento Netflix

Uno screenshot è "pubblicità" se in alto a destra c'è una barretta arancione verticale stretta accanto a testo bianco. Sullo screenshot di prova il riconoscitore Java dà il risultato giusto: 116 pixel arancioni in un riquadro 4×30, 232 pixel bianchi; sul canale TV 0 arancioni.

Misure sull'immagine di prova (base 960×540): barretta a x 808–811, y 21–47, colore circa RGB (229, 182, 93).

Algoritmo (da `AdDetectors.netflixAd`, coordinate scalate se la risoluzione cambia):

1. Riquadro x da 680 a 960, y da 0 a 90.
2. Pixel arancione: R > 180, 120 < G < 215, B < 140, R − B > 80. Pixel bianco: R, G, B tutti > 190.
3. Servono almeno 25 arancioni e 30 bianchi.
4. Il riquadro che contiene gli arancioni deve essere alto ≥ 15 px, largo ≤ 12 px e pieno almeno al 60%.

Controllo ogni 1,5 s solo quando `appId` = `netflix`.

## Riconoscimento canali TV

Sui canali TV italiani il logo nell'angolo sparisce durante gli spot: il servizio impara il logo di ogni canale e mette in muto quando manca. È sperimentale e mai provato in uso reale. Sull'immagine di prova di Cartoonito l'angolo destro ha 352 pixel di bordo (logo), quello sinistro 0.

Si lavora sui **bordi** e non sui colori, perché molti loghi sono semitrasparenti.

1. Screenshot ridotto a 480×270. Due riquadri: angolo alto sinistro e alto destro, 130×50 px ciascuno.
2. Luminanza = (3R + 6G + B) / 10. Un pixel è "bordo" se |Δx| + |Δy| > 40 rispetto ai vicini a destra e sotto.
3. **Apprendimento di una maschera:** si sommano i bordi fotogramma per fotogramma. Si conta la "varietà": la scena centrale cambia se la media delle differenze su una griglia 8×4 di luminanze medie (zona x 120–360, y 70–190) supera 15.
4. Con ≥ 15 fotogrammi e varietà ≥ 6: maschera = pixel con bordo in almeno l'80% dei fotogrammi. Valida se ha da 25 pixel al 15% dei pixel analizzati; altrimenti si ricomincia.
5. **Punteggio di una maschera:** % dei pixel della maschera che hanno bordo ora.
6. Controllo ogni 2,5 s; canale riletto ogni 8 s. Anche l'avvio del servizio conta come cambio canale.

**Regole decise con l'utente il 28/11/2026** (in aggiunta all'app Java):

- **Punteggio per angolo** (regola approvata dall'utente in una sessione a parte): per ogni logo salvato si calcola il punteggio su ciascun angolo (le due metà della maschera, N/2 pixel ciascuna). Un angolo conta solo se la maschera ha lì almeno 25 pixel. Punteggio del logo = il migliore tra gli angoli validi; se nessun angolo ha 25 pixel, si usa tutta la maschera. Motivo: durante le partite il riquadro del tempo (di solito in alto a sinistra) entra nella maschera se il logo è imparato durante una partita; quando il riquadro sparisce (replay, inizio secondo tempo) il punteggio su tutta la maschera restava tra 15 e 45 (38 nel test) e il muto non si toglieva. Funzione `corner_score` in `detectors.py`.
  - *Limiti noti:* se logo e riquadro del tempo stanno nello stesso angolo la regola non aiuta: lì contano i 3 loghi e la prova reale. Un angolo con solo il riquadro del tempo vale come "logo presente" finché il riquadro si vede (durante gli spot di solito non c'è).
- **Fino a 3 loghi per canale** (per TV e per canale), ognuno con data di apprendimento e "ultima volta visto". Punteggio del canale = il migliore tra i loghi salvati. ≥ 45 = logo presente (fine spot; aggiorna "ultima volta visto" di quel logo); < 15 per 2 controlli di fila = spot; in mezzo = stato invariato.
- **Riapprendimento a ogni cambio canale:** al cambio si ripristina e si usano subito i loghi salvati; intanto, sugli stessi screenshot, si impara una maschera nuova, per al massimo 3 minuti. Quando la maschera ha abbastanza dati:
  - se un logo salvato è stato presente (≥ 45) in almeno il 60% dei fotogrammi → confermato, aggiorna "ultima volta visto", fine riapprendimento;
  - altrimenti, se la maschera nuova è valida → si aggiunge come nuovo logo; con più di 3 loghi si toglie quello **visto meno di recente**;
  - altrimenti si ricomincia, fino allo scadere dei 3 minuti (poi si tengono i loghi salvati).
- **Armato solo dopo una conferma:** dopo un cambio canale il muto può scattare solo quando un logo è stato visto (≥ 45) almeno una volta, oppure appena imparato. Così un logo nuovo (es. natalizio) non causa un minuto di muto sbagliato; se si cambia canale durante gli spot, si sente la pubblicità fino al ritorno del programma.
- **Canale senza loghi salvati:** come nell'app Java, nessun muto finché il primo logo non è imparato.
- **Pubblicità troppo lunga:** se lo spot dura più di 8 minuti di fila, si toglie il muto, si disarma e si avvia un nuovo riapprendimento (il logo nuovo si aggiunge, gli altri restano). Ultima rete di sicurezza.
- **Salvataggio e comandi:** loghi su file per TV e canale; comandi e pulsanti "dimentica i loghi" (tutti, o di una TV) e "reimpara questo canale". La pagina web mostra per ogni canale quanti loghi ci sono e quando ognuno è stato visto l'ultima volta.

## Logica del guardiano

Ogni TV abbinata ha il suo guardiano indipendente (un thread o un task asyncio), con connessione, stato e loghi propri. Un errore su una TV non deve fermare le altre. Riferimento: `TvGuard.java`.

Ciclo di ogni guardiano:

1. Se Netflix e canali sono entrambi disattivati: ripristina, chiudi la connessione, attendi 4 s.
2. Connettiti se serve (connessione persistente, riusata tra i giri).
3. Leggi `appId`.
   - `netflix` e opzione attiva: screenshot, riconoscitore Netflix, poi attesa 1,5 s.
   - `com.webos.app.livetv` e opzione attiva: logica canali, poi attesa 2,5 s.
   - Altro: ripristina, poi attesa 4 s.
4. Inizio spot: `setMute true`; se attivo "schermo nero", anche `turnOffScreen`.
5. Fine spot: `turnOnScreen` (se l'avevamo spento noi), poi `setMute false`.

Regole:

- **Ripristina solo ciò che ha fatto il servizio:** due flag per TV, "muto messo da noi" e "schermo spento da noi". Se l'utente mette in muto col telecomando, non va toccato.
- **Errori di rete o TV spenta:** chiudi la connessione, azzera i due flag (lo stato della TV non è più noto), riprova con attesa crescente da 5 s a 60 s al massimo.
- **Allo spegnimento del servizio:** ripristino su tutte le TV prima di uscire.
- **Nessun abbinamento in background:** se una chiave non vale più, lo stato della TV lo segnala e l'utente rifa l'abbinamento.

**Regole aggiunte con l'utente il 28/11/2026** (decise in una sessione a parte):

- **Messaggio a comparsa sulla TV** con `ssap://system.notifications/createToast` e `{"message": "…"}` (permesso `WRITE_NOTIFICATION_TOAST` già nel manifesto di `TvClient`).
  - A inizio spot: "🔇 shutApp: pubblicità in muto". A fine spot, se attivo: "🔊 shutApp: fine pubblicità".
  - Con lo schermo nero attivo: prima il messaggio, poi `turnOffScreen` dopo circa 3 s.
  - Opzione "mostra messaggi sulla TV" (accesa o spenta) nella config e sulla pagina web.
  - Da verificare nella prova reale: che il messaggio compaia, dove compare e se l'emoji si vede. Se compare in alto, può disturbare gli screenshot e quindi i riconoscitori (zona Netflix in alto a destra, angoli dei loghi).
- **Volume basso invece del muto** (opzione):
  - a inizio spot si legge il volume con `ssap://audio/getVolume`, lo si salva e lo si abbassa a un livello configurabile (es. 3) con `ssap://audio/setVolume`;
  - a fine spot si rimette il volume salvato, ma **solo se è ancora quello impostato da noi**: se l'utente l'ha cambiato col telecomando, non si tocca. È la stessa regola del flag "muto messo da noi".
  - Su errore di rete o TV spenta il flag del volume si azzera come gli altri.
- **Niente suoni:** con la TV in muto non si sentirebbero, e il lettore della TV interromperebbe il programma.

**Scelte fatte durante il porting (passo 3):**

- **Muto già messo dall'utente:** prima di mettere il muto si legge lo stato con `getVolume` (`muteStatus`). Se la TV è già in muto, il muto non è "nostro" e a fine spot non si toglie.
- **Cambio canale durante lo spot:** mentre è attivo il muto, il canale si ricontrolla a ogni giro (2,5 s) invece che ogni 8 s, così il canale nuovo non resta muto.
- **Spot più breve di 3 s con schermo nero:** lo schermo non si spegne (il ritardo dopo il messaggio viene annullato).

## Requisiti Raspberry Pi e struttura

Il servizio deve girare su un Raspberry Pi 3 con Python 3 e la sola libreria esterna Pillow, installata da apt (`python3-pil`). Il Pi dell'utente ha **Raspbian 11 (bullseye) e Python 3.9.2** (Pillow da apt: 8.1): il codice deve funzionare da Python 3.9 in su e non usare funzioni di Pillow più recenti. Sul Pi girano già Pi-hole (porte 53, 80, 443), unbound, cups, ssh e un altro programma Python sulle porte 8080 e 8443.

- **Dipendenze:** solo libreria standard (`ssl`, `socket`, `json`, `urllib`, `threading` o `asyncio`) + Pillow. Niente pip se si può evitare.
- **Carico:** con 3 TV si fanno fino a 2 screenshot al secondo complessivi. Decodificare 960×540 e analizzare solo i riquadri deve restare sotto il 30% della CPU del Pi 3.
- **Config:** `/etc/shutapp-tv/config.json` per la porta web, le opzioni comuni (netflix, canali, schermo nero) e la lista delle TV con le eventuali opzioni proprie; `/var/lib/shutapp-tv/` per chiavi, flag e loghi per TV. Ogni TV è identificata dal suo codice univoco (UUID dalla ricerca SSDP) oltre che dall'IP: se l'IP cambia, il servizio la ritrova con SSDP.
- **Pagina web:** `http://IP-del-pi:8091` (porta configurabile; `install.sh` controlla che sia libera), solo rete di casa. Stato di ogni TV, opzioni, ricerca e abbinamento con PIN, rimozione TV, loghi per canale.
- **Servizio:** unit systemd `shutapp-tv.service`, utente di sistema `shutapp`, `Restart=always`, log su journald.
- **Comandi:** `shutapp-tv discover`, `shutapp-tv pair <ip>` (chiede il PIN), `shutapp-tv list`, `shutapp-tv remove <ip>`, `shutapp-tv status`, `shutapp-tv forget-logos [ip]`.

Struttura proposta:

```
shutapp-tv/
  shutapp_tv/
    ssap.py        # WebSocket TLS + SSAP + SSDP + luna
    detectors.py   # Netflix + logo canali
    guard.py       # guardiano di una TV
    store.py       # config e dati per TV
    cli.py         # comandi
    web.py         # pagina web di stato e comandi (porta 8091, titolo "shutApp")
  tests/
    fixtures/netflix_ad.png, live_cartoonito.png
    test_detectors.py
  install.sh
  shutapp-tv.service
  README.md
```

## Piano di lavoro e criteri di accettazione

L'utente vuole conferma prima di ogni intervento: Claude Code propone il piano, aspetta il sì e poi procede un passo alla volta.

- [x] Rispondere alle domande aperte con l'utente (sezione successiva).
- [x] `detectors.py` + test (19 test, `python -m unittest discover -s tests`; riduzione a 480×270 con BOX, il più vicino ad Android): Netflix = vero su `netflix_ad.png`, falso su `live_cartoonito.png`; logo: con 15 fotogrammi sintetici (sfondo che cambia + logo fisso) la maschera si forma, e senza logo il punteggio scende sotto 15; regole dei 3 loghi, riapprendimento, armamento e limite di 8 minuti provate con fotogrammi sintetici.
- [x] `ssap.py` provato contro un finto server WebSocket TLS locale (register con PIN, request/response, ping). TV finta in `tests/fake_tv.py` con certificato di prova in `tests/fixtures/`; 22 test in `tests/test_ssap.py`. TLS con `SECLEVEL=1` perché Debian rifiuta le chiavi vecchie: da verificare sulla TV vera.
- [x] `guard.py` con un finto client TV (`tests/mem_tv.py`, 21 test in `tests/test_guard.py`): muto all'inizio spot, ripristino alla fine, nessun ripristino di un muto messo dall'utente, backoff sugli errori.
- [x] Gestione di più TV: 3 guardiani simulati in parallelo, l'errore di uno non blocca gli altri (`store.py`, `service.py`, 17 test in `tests/test_service.py`). Il servizio rilegge `config.json` ogni 3 s: TV aggiunte o tolte da terminale partono o si fermano da sole. "Dimentica i loghi" da terminale lascia un file richiesta, eseguito dal servizio (anche al prossimo avvio). Ricerca SSDP per IP cambiato al massimo ogni 5 minuti per TV.
- [x] `cli.py` e `web.py` (pagina in `shutapp_tv/static/index.html`; 11 test in `tests/test_web.py`). Comandi in più rispetto al piano: `shutapp-tv run` (lo usa systemd) e `shutapp-tv options [--tv IP] nome=valore`. Pagina web: le richieste che cambiano qualcosa vogliono l'intestazione `X-ShutApp: 1` e si accettano solo IP, localhost, nome del Pi e `*.local` (protezione da siti esterni e DNS rebinding).
- [x] `install.sh`, `uninstall.sh`, unit `shutapp-tv.service`, `run.py`, `README.md` in italiano, `pacchetto.ps1` (crea `dist/shutapp-tv.tar.gz`). Sintassi verificata per Python 3.9 e bash; **install.sh non ancora provato su un Pi vero**. Il comando `/usr/local/bin/shutapp-tv` deve girare come utente `shutapp` (es. `sudo -u shutapp`), altrimenti `key.json` creato da root non è leggibile dal servizio.
- [ ] Prova reale guidata con l'utente: abbinamento delle 2 TV, una pubblicità Netflix, un canale fino agli spot.

- [x] Strumenti per studiare nuovi casi: `shots.py` + pulsanti "📸 Pubblicità / 📸 Programma" nella pagina, zip da scaricare, comando `shutapp-tv screenshot <ip> <etichetta>` (nome file con data, TV, app, canale, etichetta; massimo 300). Comando di prova `shutapp-tv prova-luce <ip>` (`lab.py`): legge `backlight`/`oledLight` con `settings/getSystemSettings`, prova a cambiarla con `settings/setSystemSettings` e poi con il trucco luna, e la rimette. TV principale dell'utente: **LG 55QNED93A6A** (QNED, LCD mini-LED → chiave `backlight`).
- [x] ~~Schermo scuro invece che nero~~: **scartato dall'utente il 28/11/2026** (poi ripreso il 05/12/2026 con il conto alla rovescia, vedi sotto). Il contrasto basso scurisce anche gli screenshot (102 → 35), quindi i riconoscitori non vedrebbero la fine dello spot; la sola retroilluminazione scurisce poco perché l'utente la tiene già a 25. Si usa lo schermo nero vero (`turnOffScreen`), che non disturba gli screenshot. Il comando `prova-luce` resta come strumento di prova. Idea non fatta, se mai servisse: con lo schermo scuro su Netflix cercare la barretta con soglie relative (il video protetto è nero).
- [x] **Prime Video e Disney+**: `detectors.prime_ad` e `detectors.disney_ad`, opzioni `prime` e `disney` (attive di base), tabella `STREAMING` in `guard.py` (appId → opzione, nome, riconoscitore; controllo ogni 1,5 s come Netflix). Verificati su tutti i 50 screenshot dell'utente: 0 errori, nessun falso allarme incrociato. Scorciatoia: se l'angolo alto destro è quasi nero (film) la risposta è immediata. 8 screenshot veri copiati in `tests/fixtures/` (`prime_*`, `disney_*`, `netflix_film.jpg`). **Da provare sulla TV vera.** Misure:
  - `appId`: Prime Video = `amazon`, Disney+ = `com.disney.disneyplus-prod`. Video protetto nero come su Netflix.
  - **Prime Video, spot:** "pillola" grigio scuro in alto a destra (circa x 838–912, y 36–63) con **"Ad"** giallo (circa RGB 192,178,99; x 852–866, y 47–54) e conto alla rovescia bianco ("Ad 0:31"). Nell'angolo 680–960 × 0–90: circa 1500 pixel grigi, 26 gialli, 60 bianchi. Anche nel primo fotogramma con i comandi del lettore la pillola c'è.
  - **Disney+, spot:** "Pubblicità | 0:26" in bianco in alto a destra (y circa 39–50) e sotto una barretta orizzontale di 2 px (y 56–57, x 818–906): parte dorata (circa RGB 217,190,112) che cresce da sinistra, resto grigio. Bianchi circa 160, dorati da 12 (inizio spot) a 84 (fine).
  - **Film o serie (entrambe):** 0 pixel chiari nell'angolo alto destro, anche con i comandi del lettore aperti (titolo in alto a sinistra, barra in basso).
- [ ] **Cartoonito** (23 screenshot di spot + 13 di programma, 28/11/2026): il logo "CARTOONITO HD" in alto a destra è **identico e opaco** sia nel programma sia negli spot (quadrato del logo RGB ≈ 123,216,182 in tutti i 36 fotogrammi), quindi né il metodo del logo né la sua trasparenza aiutano. Segni trovati negli spot:
  - **sigle d'inizio pausa:** cartelli a tutto schermo "TRA POCO" (sfondo blu) e "PUBBLICITÀ" (sfondo verde), poi cornici rosa con una piccola scritta "Pubblicità" in basso a destra e il cartello "CARTOONITO" su verde;
  - **bande nere sopra e sotto** (spot in formato cinema) in 5 spot su 23, mai nel programma (13 su 13 a tutto schermo);
  - piccola scritta "PUBBLICITÀ" in basso a sinistra in 2 spot (messa dall'inserzionista, non sempre).
  Nessun segno presente in tutti gli spot. Idea: riconoscere la **sigla d'inizio pausa** (muto) e la **sigla di fine pausa** (da raccogliere: screenshot nei secondi in cui ricomincia il cartone), con un limite di durata come rete di sicurezza. Prima aggiungere un comando che salva gli screenshot della TV, poi raccogliere screenshot durante uno spot e durante il film. Da verificare che il segno della pubblicità si veda nello screenshot (il video protetto risulta nero). Se si vede: un riconoscitore per app, come per Netflix, con i loro `appId` e i test.

- [x] **Scritte di pubblicità sui canali** (29/11/2026, richiesta dell'utente): opzione `live_text` ("Canali TV: scritte", **spenta di base**, separata dal logo `live`) e `text_hold` (secondi di muto dopo l'ultima scritta vista, base 25). Su Frisbee "PUBBLICITÀ" compare in alto a destra (circa x 840–930, y 33–50) **all'inizio di ogni spot**, poi sparisce; "Promo" durante l'autopromozione. `adtext.py`: i 4 angoli (360×110) in scala di grigi, ingranditi 2×, soglia 170 (scritta chiara → nera su bianco), angoli troppo scuri (< 0,2% di chiari) o troppo chiari (> 35%) saltati, poi un solo avvio di Tesseract (`--psm 11 -l eng`, `OMP_THREAD_LIMIT=1`) con gli angoli uno sotto l'altro. Parole (senza accenti, vale anche l'inizio parola, e le lette male con somiglianza ≥ 0,8 e lunghezza simile): pubblicita, promo, promozionale, telepromozione, pubbliredazionale, televendita; elenco cambiabile con `"ad_words"` in `config.json`. Sui 77 screenshot di Frisbee: tutte le scritte leggibili trovate, **nessun falso allarme** sul cartone, 0,16 s per screenshot sul PC (Tesseract 5.4, installato sul PC con winget). Il muto è logo **oppure** scritta. `install.sh` installa `tesseract-ocr`; senza Tesseract l'opzione non fa niente e lo stato lo dice. 6 screenshot `frisbee_*` in `tests/fixtures/`, test in `tests/test_adtext.py` (saltati se manca Tesseract) e `TextGuardTest`. **Sul Pi (29/11/2026):** 11 test passati con Tesseract 4.1, ma **1,8 s a lettura** avviando il programma ogni volta: controlli ogni 5 s circa, e l'utente segnala un canale (non ricorda quale) con "pubblicità" che dura **circa 2 s**, non riconosciuta. Misura sul PC: 121 ms su 156 sono l'avvio di Tesseract. **Correzione:** Tesseract tenuto caricato con la sua libreria C via `ctypes` (`TessLib` in `adtext.py`; nessuna libreria Python in più; `libtesseract.so.4/5` o `libtesseract-5.dll`), provata prima in un processo a parte (`_library_is_safe`: alcune 4.x chiudono il programma se la lingua di sistema non è "C"); se non va, si usa il programma come prima. Sul PC 25–43 ms a lettura, stessi risultati del programma (test `test_libreria_come_programma`). Con `live_text` attiva la pausa tra i controlli è **0,5 s** (`Timing.live_text`) invece di 2,5; il logo si analizza comunque ogni 2,5 s (`last_logo_step`, ultimo verdetto riusato in mezzo), così le sue regole restano uguali. **Sul Pi con la libreria:** 12 test passati, la prova in un processo a parte riesce (Tesseract: libreria), **434 ms a lettura** invece di 1809; un controllo ogni 1,3–1,7 s circa (screenshot + lettura + 0,5 s). **Da provare:** prova reale; serve uno screenshot (📸 Pubblicità) del canale con la scritta di 2 s.

- [x] **Schermo scuro con conto alla rovescia** (05/12/2026, richiesta dell'utente; riprende l'idea scartata il 28/11). L'utente: sui canali le funzioni restano spente (i canali non tolgono il logo); su Netflix, Prime e Disney+ il muto funziona e vuole uno schermo **molto scuro ma che si intraveda**, con un conto alla rovescia **invece di continuare ad analizzare lo schermo**. Così si supera il problema del 28/11: con il contrasto basso gli screenshot sono scuri, ma durante il conto non servono.
  - `adtext.ad_seconds`: angolo 720–960 × 0–90 ingrandito 3×, soglia 130, Tesseract; `parse_seconds` prende "m:ss", altrimenti l'ultimo numero (Netflix "09"). Sugli 8 screenshot veri: Prime 18 e 31, Netflix 9, Disney+ 26 e 1, film = nessun tempo.
  - `guard.py`: opzioni `dim` (spenta di base) e `dim_level` (contrasto, base 15). A spot riconosciuto: muto come sempre, poi **due letture che tornano** (la seconda ≈ la prima meno il tempo passato, ±3 s; 5–300 s) e solo allora `backlight`/`oledLight` a 0 e `contrast` a `dim_level` (`set_picture_settings`: ssap, poi trucco luna). Fino a `dim_until` niente screenshot: ogni 2 s solo `foreground_app` (se cambia app o si spegne l'opzione, si rimette tutto). Allo scadere: luce rimessa, attesa 1,5 s (`Timing.after_dim`), poi screenshot: se c'è ancora spot si rilegge il tempo, altrimenti si toglie il muto. Tempo non letto o TV che rifiuta: solo muto (un tentativo per spot, `dim_failed`). Dal 06/12/2026 (l'utente: "ancora troppo luminosa") si abbassa anche `brightness` all'opzione `dim_brightness` (base 25; il menu della TV la tiene a 50); se la TV non la dice, si toccano solo luce e contrasto. Con `dim` attivo lo schermo nero non si usa. Nella pagina, su richiesta dell'utente, una barra a segmenti "Schermo durante gli spot: Normale | Nero | Scuro" (radio nascosti, `screenBox` in `index.html`) scrive `blank`/`dim`; luminosità e contrasto compaiono sotto solo con Scuro.
  - Valori di prima in `PictureMemory` → `store.FilePictureMemory` (`/var/lib/shutapp-tv/<id-tv>/picture.json`, solo mentre lo schermo è scuro). Si salvano solo se non ce ne sono già (non si scambiano mai valori scuri per originali) e si rimettono anche al **ricollegamento** (Pi riavviato, TV spenta, rete giù) e allo spegnimento del servizio.
  - Test: `DimGuardTest` (11 test, TV finta con `picture`), `TimerTextTest`, `test_tempo_della_pubblicita`, `test_luce_e_contrasto_su_file`.
  - **Da provare sulla TV vera:** che il trucco luna non faccia comparire niente sullo schermo; quanto è scuro con contrasto 15; se il tempo mostrato è quello di tutta la pausa o del singolo spot (nel secondo caso fra uno spot e l'altro si vede per 2–3 s la luce piena); che dopo 1,5 s dalla luce rimessa lo screenshot sia di nuovo chiaro (se no, il muto si toglierebbe per un attimo).

Pronto quando: i test passano, il servizio parte da solo al riavvio del Pi e la prova reale su Netflix mette e toglie il muto entro 3 s dall'inizio e dalla fine dello spot.

## Ricerca su progetti simili (28/11/2026)

- **AdVent** (github.com/denis-stepanov/advent, GPL-3.0): Raspberry Pi che riconosce le **sigle audio d'inizio e fine pausa** (non i singoli spot) con impronte audio (Dejavu). Ingresso dall'uscita ottica S/PDIF della TV con scheda HiFiBerry Digi+ I/O; il microfono è sconsigliato perché col muto "muta ma non smuta mai". Che l'uscita ottica resti attiva col muto è dato per implicito, non provato. Parametri: fine pausa = sigla di fine; **muto massimo 600 s**; **30 s di "tempo morto"** dopo l'inizio in cui non si fa niente. Database di sigle condiviso (13 canali, soprattutto francesi). Pi 4: Dejavu circa 80% di CPU. Comando del muto via PulseAudio o telecomando IR (BroadLink).
- **Gist di mirono** (OCR in ebraico): cerca una scritta fissa della pausa in un riquadro dello schermo; muto dopo 4 riconoscimenti, **toglie il muto solo dopo 5 s senza scritta**, per evitare buchi da letture mancate.
- **Channels DVR / Comskip**: anche con la registrazione completa, gli utenti segnalano molti errori sui canali americani. Il logo resta l'indicatore più citato in letteratura.
- Nessun progetto trovato per LG webOS con screenshot via rete.
- Da riprendere: per le sigle visive (strato 2) le regole di AdVent (sigla di fine, tempo morto, muto massimo); per lo streaming, eventualmente aspettare 2 controlli senza scritta prima di togliere il muto.

## Domande aperte (risolte il 28/11/2026)

| Domanda | Risposta |
| --- | --- |
| Sistema e Python del Pi | Raspbian 11 (bullseye), Python 3.9.2 |
| Pagina web | Sì, sulla porta 8091 (la 8080 è occupata) |
| Opzioni per TV | Lista di TV con marca (per ora solo LG); opzioni comuni con possibilità di sovrascriverle per TV |
| IP delle TV | 2 TV smart con IP diversi; la terza non è smart ed è esclusa. Ritrovate con SSDP se l'IP cambia |
| App sul telefono | La parte TV gira solo sul Pi. L'app Android non si modifica in questo lavoro |

## Prompt di avvio per Claude Code

Decomprimi lo zip `ADdio-consegna.zip` in una cartella vuota, aprila con Claude Code e incolla questo messaggio:

```
Leggi HANDOFF.md: è il passaggio di consegne per portare il "Guardiano TV" di ADdio
(app Android in adquiet/, codice Java di riferimento in adquiet/src/it/adquiet/)
su un Raspberry Pi 3 come servizio Python, con supporto a più TV LG (ne ho 3).
Le immagini di prova sono in tests/fixtures/.
Rispondi in italiano e in modo conciso. Prima di scrivere codice proponimi il piano
e aspetta la mia conferma; fai lo stesso prima di ogni passo importante.
Comincia facendomi le domande aperte della sezione "Domande aperte".
```

Nello zip `HANDOFF.md` è una copia di questo documento: se cambi qualcosa qui, aggiorna anche quella o dillo a Claude Code.
