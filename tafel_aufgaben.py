"""Aufgaben des Arbeitsblatts für die digitale Tafel (Server-Adapter).

Diese Datei gehört zum INHALT des Arbeitsblatts (wie templates/ab_inhalt.html): Wer ein neues AB
baut, ändert hier die Tafel-Fassungen. Die Lösungen bleiben auf dem Server und gehen nie an die
Schüler:innen.

Zwei Dinge sind hier beschrieben:
1. VARIANTEN      – die leeren Tafel-Aufgaben (eine Fassung je Aufgabe) samt Lösung, die live gelöst werden.
                    Das ist der EINZIGE Teil, der für ein neues Arbeitsblatt neu geschrieben wird.
2. AbAdapter      – inhaltsunabhängig: liest die AB-Antworten und füllt damit die Tafel-Aufgaben vor.
                    Regel: Tafel-Feld k einer Aufgabe N = AB-Eingabefeld a<N>.f<k> (Reihenfolge in ab_inhalt.html).
"""
import json

from tafel.aufgaben import feld_ids, zelle

# Es gibt bewusst nur EINE Fassung je Aufgabe (keine Niveaus A/B/C). Die Tafel braucht aber einen Schlüssel
# für den Knopf in der Aufgabenliste; er steht nur dort (Knopftext) und erscheint nicht auf der Tafel.
KNOPF = "an die Tafel"

# ---------- Tafel-Fassungen (leer + Lösung) ----------
# lueckentext: teile (None = Lücke), loesung je Lücke (Liste akzeptierter Antworten), wortbank
# zuordnung:   links (Zeilen), optionen, loesung {zeile: option}
# mc:          frage, optionen, loesung
# richtigfalsch: aussagen [(Text, "richtig"|"falsch")]
# freitext:    frage
def _schalen(*zahlen):
    """„2,1“ darf auch als „2 1“, „2-1“, „2/1“ … geschrieben werden."""
    return [t.join(str(z) for z in zahlen) for t in (",", ", ", " ", "-", "/", ";", "|", ".")]


# Die Tafel-Fassungen entsprechen dem AB (gleiche Felder, gleiche Reihenfolge wie in ab_inhalt.html): Was eine Person
# im AB eingetragen hat, steht an der Tafel schon in den Feldern und lässt sich dort bearbeiten – je Aufgabe passend:
#   tabelle (Aufgabe 1, 2, 4, 5, 6): Tabelle mit Eingabefeldern (Tastatur) und Ankreuzfeldern
#   lueckentext (3) · freitext (7)   – Aufgabe 6 (Interview): Musterlösung = Beispiel-Interview
# tabelle: spalten, breiten (Gewichte), zeilen = Zellen: str = fester Text, "F" = Eingabefeld, "Z" = Zifferneingabe,
#          "H" = Ankreuzfeld; Felder heißen c0, c1, … in Lesereihenfolge (wie die Eingabefelder im AB).
VARIANTEN = {
    "1": {"titel": "Aufgabe 1 · Die Baustelle entdecken", "typ": "tabelle",
          "frage": "Erkunde das Diorama und notiere jeweils den Namen des Bereichs aus der Infobox.",
          "spalten": ["Das siehst du im Diorama", "Bereich"], "breiten": [3.3, 1.5], "schrift": 19,
          "zeilen": [["Lastkähne bringen Steinblöcke über den großen Fluss.", "F"],
                     ["Steinmetze lösen Blöcke mit Meißeln aus dem Fels.", "F"],
                     ["Mannschaften ziehen Blöcke auf Holzschlitten.", "F"],
                     ["Ein schräger Weg aus Lehmziegeln wächst mit der Pyramide.", "F"],
                     ["Hinter einer hohen Mauer stehen lange Schlafhallen.", "F"],
                     ["Aus den Öfen steigt Rauch, hier wird Brot gebacken.", "F"],
                     ["Hier werden Meißel geschärft und Seile gedreht.", "F"]],
          "loesung": [["Nil", "der Nil", "Fluss Nil", "Hafen", "Kanal", "Hafen und Kanal"],
                      ["Steinbruch", "Steinbrüche", "der Steinbruch", "die Steinbrüche"],
                      ["Transport", "Transport auf Schlitten", "Schlitten", "Schlittentransport"],
                      ["Rampe", "die Rampe"],
                      ["Arbeiterstadt", "die Arbeiterstadt", "Arbeiterdorf"],
                      ["Versorgung", "Bäckerei", "Backstube", "Brot, Bier und Fisch", "Großbäckerei"],
                      ["Werkstatt", "Werkstätten", "Schmiede", "Werkstätten und Werkzeuge"]]},
    "2": {"titel": "Aufgabe 2 · Steckbrief der Cheops-Pyramide", "typ": "tabelle",
          "frage": "Ergänze den Steckbrief mit den Angaben aus den Infoboxen.",
          "spalten": ["Frage", "Antwort"], "breiten": [3, 1.8], "schrift": 19,
          "zeilen": [["Für welchen König wurde die Pyramide gebaut?", "F"],
                     ["Wann regierte er ungefähr?", "F"],
                     ["Wie hoch war die Pyramide ursprünglich?", "F"],
                     ["Wie lang ist eine Seite?", "F"],
                     ["Wie viele Steinblöcke wurden verbaut?", "F"],
                     ["Wie schwer waren die meisten Blöcke?", "F"],
                     ["Wie lange dauerte der Bau?", "F"],
                     ["Wer gilt als Baumeister?", "F"]],
          "loesung": [["Cheops", "König Cheops", "Chufu", "Cheops (Chufu)", "Khufu"],
                      ["um 2600 v. Chr.", "2600 v. Chr.", "um 2600 v.Chr.", "2600 v.Chr.", "um 2600 vor Christus",
                       "2600 vor Christus", "vor 4600 Jahren", "2600 v Chr"],
                      ["146 m", "146 Meter", "146", "etwa 146 m", "ca. 146 m", "146m", "etwa 146 Meter", "ca. 146 Meter"],
                      ["230 m", "230 Meter", "230", "rund 230 m", "ca. 230 m", "230m", "rund 230 Meter", "ca. 230 Meter"],
                      ["2,3 Millionen", "ca. 2,3 Millionen", "2.300.000", "2300000", "2,3 Mio.", "2,3 Mio",
                       "etwa 2,3 Millionen", "2,3 Millionen Blöcke"],
                      ["2,5 t", "2,5 Tonnen", "etwa 2,5 t", "ca. 2,5 t", "2,5t", "2500 kg", "etwa 2,5 Tonnen",
                       "ca. 2,5 Tonnen"],
                      ["20 Jahre", "etwa 20 Jahre", "ca. 20 Jahre", "rund 20 Jahre", "20"],
                      ["Hemiunu", "Wesir Hemiunu", "der Wesir Hemiunu", "Hemiunu (Wesir)"]]},
    "3": {"titel": "Aufgabe 3 · Die Reise eines Steinblocks", "typ": "lueckentext",
          "teile": ["Die meisten Blöcke kommen aus einem ", None, " direkt neben der Pyramide. Steinmetze lösen sie mit "
                    "Meißeln aus ", None, " aus dem Fels. Den weißen Kalkstein für die Verkleidung bringen ", None,
                    " über den ", None, " bis zum Hafen. Dort wird der Block auf einen hölzernen ", None,
                    " geladen. Ein Arbeiter gießt ", None, " auf den Sand, damit der Schlitten leichter gleitet. Über eine ",
                    None, " aus Lehmziegeln und Schutt geht es nach oben. Dort schieben Arbeiter den Block mit ", None,
                    " an seinen Platz."],
          "loesung": [["Steinbruch"], ["Kupfer"], ["Schiffe", "Lastkähne", "Lastschiffe", "Boote"], ["Nil"],
                      ["Schlitten", "Holzschlitten"], ["Wasser"], ["Rampe"], ["Hebeln", "Hebel", "Holzhebeln"]],
          "wortbank": ["Steinbruch", "Kupfer", "Schiffe", "Nil", "Schlitten", "Wasser", "Rampe", "Hebeln",
                       "Rädern", "Eisen"]},
    "4": {"titel": "Aufgabe 4 · Viele Berufe auf einer Baustelle", "typ": "tabelle",
          "frage": "Ordne jeder Tätigkeit den passenden Beruf zu: Baumeister, Schreiber, Steinmetz, Bäcker, "
                   "Kupferschmied, Wasserträger.",
          "spalten": ["Tätigkeit", "Beruf"], "breiten": [3, 1.8],
          "zeilen": [["entwirft den Plan für das ganze Bauwerk", "F"],
                     ["notiert Lieferungen und Vorräte auf Papyrus", "F"],
                     ["schlägt Blöcke aus dem Kalkstein", "F"],
                     ["gießt Wasser vor den Schlitten", "F"],
                     ["schärft die Meißel und gießt neue", "F"],
                     ["backt Brot für die Arbeiter", "F"]],
          "loesung": [["Baumeister", "Baumeisterin", "der Baumeister"],
                      ["Schreiber", "Schreiberin", "der Schreiber"],
                      ["Steinmetz", "Steinmetze", "Steinmetzin", "der Steinmetz"],
                      ["Wasserträger", "Wasserträgerin", "der Wasserträger"],
                      ["Kupferschmied", "Schmied", "Kupferschmiedin", "der Kupferschmied"],
                      ["Bäcker", "Bäckerin", "der Bäcker"]]},
    "5": {"titel": "Aufgabe 5 · Wer baute die Pyramide – richtig oder falsch?", "typ": "tabelle",
          "frage": "Kreuze an, ob die Aussage richtig oder falsch ist.",
          "spalten": ["Aussage", "richtig", "falsch"], "breiten": [4, 1, 1], "schrift": 19,
          "zeilen": [["Die Pyramide wurde von Sklaven gebaut.", "H", "H"],
                     ["Viele Bauern arbeiteten während der Nilflut auf der Baustelle.", "H", "H"],
                     ["Ein Teil des Lohns wurde in Brot und Bier bezahlt.", "H", "H"],
                     ["Die Blöcke wurden auf Wagen mit Rädern transportiert.", "H", "H"],
                     ["Man weiß heute ganz genau, wie die Rampe aussah.", "H", "H"],
                     ["Verletzte Arbeiter wurden medizinisch versorgt.", "H", "H"]],
          "loesung": [["false"], ["true"], ["true"], ["false"], ["true"], ["false"],
                      ["false"], ["true"], ["false"], ["true"], ["true"], ["false"]]},
    "6": {"titel": "Aufgabe 6 · Interview mit Ipi", "typ": "tabelle",
          "frage": "Notiere drei Fragen an Ipi und fasse seine Antworten in eigenen Worten zusammen.",
          "spalten": ["Meine Frage", "Ipis Antwort"], "breiten": [1, 1.4], "schrift": 19,
          "zeilen": [["F", "F"], ["F", "F"], ["F", "F"]],
          "loesung": [["Bist du ein Sklave?"], ["Nein, er ist Bauer und arbeitet zur Nilflut für den König."],
                      ["Was bekommst du als Lohn?"], ["Brot, Bier, Zwiebeln, manchmal Fisch oder Fleisch."],
                      ["Wie zieht ihr die Steine?"], ["Auf Holzschlitten, vorne gießt einer Wasser auf den Sand."]]},
    "7": {"titel": "Aufgabe 7 · Ohne Nil keine Pyramide", "typ": "freitext",
          "frage": "Der Nil war für den Pyramidenbau sehr wichtig. Erkläre mit mindestens zwei Gründen, warum. "
                   "Denke an die Steine, an die Arbeiter und an die Nilflut."},
}


def _gemischt(liste):
    """Feste, aber nicht triviale Reihenfolge (die Lösung soll nicht einfach dastehen)."""
    return sorted(liste, key=lambda t: (len(t) * 7 + sum(map(ord, t))) % 11)


def aufgabenliste():
    return [{"aufgabe_id": nr, "titel": v["titel"], "typ": v["typ"],
             "niveaus": [KNOPF]} for nr, v in VARIANTEN.items()]


def aufgabe_leer(aufgabe_id, niveau):
    f = VARIANTEN.get(aufgabe_id)
    if f is None or niveau != KNOPF:
        return None
    typ = f["typ"]
    daten = {"aufgabe_id": aufgabe_id, "niveau": "", "titel": f["titel"], "aufgabentyp": typ}
    if typ == "lueckentext":
        teile, n = [], 0
        for teil in f["teile"]:
            if teil is None:
                teile.append({"feld": f"l{n}"})
                n += 1
            else:
                teile.append({"text": teil})
        daten.update(teile=teile, wortbank=list(f["wortbank"]))
    elif typ == "zuordnung":
        daten.update(zeilen=[{"feld": f"z{i}", "text": t} for i, t in enumerate(f["links"])],
                     optionen=list(f["optionen"]))
    elif typ == "tabelle":
        n, zeilen = 0, []
        for zeile in f["zeilen"]:
            neu = []
            for z in zeile:
                if z in ("F", "Z", "H"):
                    zelle = {"feld": f"c{n}"}
                    n += 1
                    if z == "H":
                        zelle["art"] = "haken"
                    if z == "Z":
                        zelle["zahl"] = True
                    neu.append(zelle)
                else:
                    neu.append({"text": z})
            zeilen.append(neu)
        daten.update(frage=f.get("frage", ""), spalten=list(f["spalten"]),
                     breiten=list(f.get("breiten", [])), zeilen=zeilen, kartenbreite=700)
        if f.get("schrift"):
            daten["schrift"] = f["schrift"]
    elif typ == "schalen":
        daten.update(frage=f["frage"], kern=f["kern"], kartenbreite=640)
    elif typ == "mc":
        daten.update(frage=f["frage"], optionen=list(f["optionen"]))
    elif typ == "richtigfalsch":
        daten.update(aussagen=[{"feld": f"r{i}", "text": t} for i, (t, _) in enumerate(f["aussagen"])])
    else:
        daten.update(frage=f["frage"])
    return daten


def loesung(aufgabe_id, niveau):
    f = VARIANTEN.get(aufgabe_id)
    if f is None or f["typ"] == "freitext":
        return None
    typ = f["typ"]
    if typ == "lueckentext":
        return {f"l{i}": list(alt) for i, alt in enumerate(f["loesung"])}
    if typ == "tabelle":
        return {f"c{i}": list(alt) for i, alt in enumerate(f["loesung"])}
    if typ == "schalen":
        return {f"s{i}": list(alt) for i, alt in enumerate(f["loesung"])}
    if typ == "zuordnung":
        return {f"z{i}": [f["loesung"][t]] for i, t in enumerate(f["links"])}
    if typ == "mc":
        return {"wahl": [f["loesung"]]}
    if typ == "richtigfalsch":
        return {f"r{i}": [u] for i, (_, u) in enumerate(f["aussagen"])}
    return None


# ---------- Antworten aus dem AB (Karten und vorbelegte Tafel-Aufgaben) ----------
# Dieser Teil ist INHALTSUNABHÄNGIG – er liest nur VARIANTEN. Regel: Die Felder einer Tafel-Aufgabe stehen in derselben
# Reihenfolge wie die Eingabefelder (input/textarea) dieser Aufgabe in ab_inhalt.html (AB-Feld a<N>.f<k> = k-tes Tafel-Feld).
# Sonderfälle: Schalenmodell (typ "schalen") liest das Widget a<N>.w1, Freitext (typ "freitext") das Feld a<N>.f1.
class _Anonym:
    id, name, ist_lehrer = "", "", False


class AbAdapter:
    """Liest die Antworten einer Person aus der Tabelle `antworten` und liefert sie als Tafel-Karten bzw. Tafel-Aufgaben."""

    def __init__(self, get_db, anzahl_aufgaben):
        self.get_db = get_db
        self.anzahl = anzahl_aufgaben

    # ----- Tafel-Seite (leere Aufgaben, Lösungen) -----
    def aufgabenliste(self):
        return aufgabenliste()

    def aufgabe_leer(self, aufgabe_id, niveau):
        return aufgabe_leer(aufgabe_id, niveau)

    def loesung(self, aufgabe_id, niveau):
        return loesung(aufgabe_id, niveau)

    def niveau_des_schuelers(self, schueler_id, aufgabe_id):
        return KNOPF

    # ----- Antworten der Schüler:innen -----
    def _felder(self, schueler_id):
        db = self.get_db()
        try:
            return {r[0]: r[1] for r in db.execute(
                "SELECT feld, wert FROM antworten WHERE schueler_id=?", (schueler_id,)).fetchall()}
        finally:
            db.close()

    @staticmethod
    def _schalen(felder, nr):
        """Elektronen je Schale aus dem Schalenmodell-Widget des ABs (Punkte {r: Schale, w: Winkel})."""
        try:
            punkte = json.loads(felder.get(f"a{nr}.w1") or "[]")
        except ValueError:
            punkte = []
        zaehler = [0, 0, 0]
        for p in punkte if isinstance(punkte, list) else []:
            if isinstance(p, dict) and isinstance(p.get("r"), int) and 0 <= p["r"] < 3:
                zaehler[p["r"]] += 1
        return zaehler

    def aufgabe_befuellt(self, schueler_id, aufgabe_id, person):
        """Die Tafel-Aufgabe, in der schon steht, was die Person im AB eingetragen hat (None, wenn es keine
        Tafel-Fassung gibt). Die Felder bleiben an der Tafel bearbeitbar."""
        nr = str(aufgabe_id)
        objekt = aufgabe_leer(nr, KNOPF)
        if objekt is None:
            return None
        felder = self._felder(schueler_id)
        typ = objekt["aufgabentyp"]
        vorhanden = {}
        if typ == "schalen":
            for k, n in enumerate(self._schalen(felder, nr)):
                if n:
                    vorhanden[f"s{k}"] = str(min(n, 18))
        elif typ == "freitext":
            wert = (felder.get(f"a{nr}.f1") or "").strip()
            if wert:
                vorhanden["text"] = wert[:2000]
        else:                                                        # Lückentext, Tabelle, …: Feld k = AB-Feld k
            for k, fid in enumerate(feld_ids(objekt), start=1):
                wert = (felder.get(f"a{nr}.f{k}") or "").strip()
                if zelle(objekt, fid).get("art") == "haken":         # Ankreuzfeld: nur „angekreuzt“ übernehmen
                    wert = "true" if wert == "true" else ""
                elif wert == "false":
                    wert = ""
                if wert:
                    vorhanden[fid] = wert[:60]
        objekt["felder"] = {k: {"wert": w, "von_id": person.id, "von": person.name, "status": None, "alt": None}
                            for k, w in vorhanden.items()}
        objekt["quelle"] = schueler_id
        return objekt

    @staticmethod
    def _karte_inhalt(o):
        """Antwort als Karte (Lückentext → Segmente, Tabelle → Zeilenpaare, sonst Text)."""
        wert = lambda fid: ((o.get("felder") or {}).get(fid) or {}).get("wert", "")  # noqa: E731
        typ = o["aufgabentyp"]
        if typ == "lueckentext":
            return "lueckentext", {"segmente": [{"luecke": wert(t["feld"]) or "…"} if "feld" in t else {"text": t["text"]}
                                                 for t in o["teile"]]}
        if typ == "tabelle":
            def zeige(z):
                if "feld" not in z:
                    return z.get("text", "")
                w = wert(z["feld"])
                return ("✓" if w == "true" else "–") if z.get("art") == "haken" else (w or "…")
            paare = []
            for zeile in o["zeilen"]:
                if zeile and "feld" not in zeile[0]:
                    paare.append([zeile[0]["text"], " · ".join(zeige(z) for z in zeile[1:])])
                else:
                    paare += [[(o["spalten"][i] if i < len(o["spalten"]) else ""), zeige(z)] for i, z in enumerate(zeile)]
            return "zuordnung", {"paare": paare}
        if typ == "schalen":
            n = [int(wert(f"s{k}") or 0) for k in range(3)]
            return "freitext", {"text": f"{sum(n)} Elektronen gesetzt (" + " · ".join(f"Schale {k + 1}: {x}" for k, x in enumerate(n)) + ")"}
        return "freitext", {"text": wert("text") or "…"}

    def aufgaben_des_schuelers(self, schueler_id):
        ergebnis = []
        for nr, v in VARIANTEN.items():
            o = self.aufgabe_befuellt(schueler_id, nr, _Anonym)
            typ, inhalt = self._karte_inhalt(o)
            ergebnis.append({"aufgabe_id": nr, "titel": v["titel"], "typ": typ, "niveau": "",
                             "bearbeitet": bool(o["felder"]), "inhalt": inhalt})
        return ergebnis

    def aufgabe_des_schuelers(self, schueler_id, aufgabe_id):
        return next((a for a in self.aufgaben_des_schuelers(schueler_id) if a["aufgabe_id"] == str(aufgabe_id)), None)
