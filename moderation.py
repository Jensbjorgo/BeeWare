"""Finds text in a report that may identify a person: names, phone numbers, number plates and handles.

Place names that contain a person's name, such as Karl Johan, Kirsten Flagstads plass or a stop named
after someone, are not flagged. The filter only flags; people decide what happens next.
"""

from __future__ import annotations

import re
from collections.abc import Iterable

# Common first names in Norway, from Statistics Norway's lists, plus common names among
# immigrants. Names that are also everyday words are in AMBIGUOUS_NAMES instead.
FIRST_NAMES = set("""
ada adam adrian agnes agnieszka ahmad ahmed ahmet aisha aksel alba aleksander alexander alf ali
alice alma amalie amanda amina amir anders andrea andreas ane anette ann anna anne annette
anton arild arne arnt arvid asbjørn astrid atle aud audun ayesha
beate benedicte benjamin bent bente berit bilal birgit birger bjørg bjørnar børge brage brita
camilla carina carl caroline cathrine cecilie charlotte christian christine christoffer
dagny daniel david
edvard egil eilif einar eirik eivind elias elin eline elise elisabeth elisabet ella ellen elsa
emil emilie emma endre erik erlend erling eskil espen even eva
fatima filip finn frida fredrik frode
gaute geir gerd gisle grete gudrun gunhild gunn gunnar guro gustav
halvard halvor hamza hanna hanne harald hassan hedda hege heidi helene helge hellen henning
henriette henrik herman hilde hussein håkon håvard
ibrahim ida ina inga ingeborg inger ingrid ingunn ingvild irene isabella isak ismail ivar
jakob jakub jamal janne jan jannicke jarle jenny jens jesper joakim johan johanna johannes john
jon jonas jonathan jorunn josefine julian julie jørgen jørn
kaja kamilla karen kari karim karin karl karoline kasper katarzyna katrine kenneth kevin khalid
kim kine kjell kjersti kjetil knut kristian kristin kristine kristoffer kåre
laila lars lasse lea leah leif lena lene leo leon liam linda linn linnea live ludvig lukas
magdalena magne magnus maja malin maren margit margrethe mari maria marianne marie marit marius
markus marte martin martine maryam mathias mathilde mats mehmet merete mia michael mikkel milla
mohamad mohamed mohammad mohammed mona monica monika morten muhammad mustafa
nikolai nils nina noah noor nora
oda ola olaf olav ole oliver olivia omar oscar oskar oddvar
patrick paul peter petter piotr preben pål
ragnar ragnhild randi rasmus reidar reidun renate richard rikke rita robert robin rolf ronja
ronny roy ruth rønnaug
sander sara sebastian selma signe sigmund sigrid sigrun sigurd silje simen simon sindre siri
sissel sivert snorre sofia sofie solveig sondre stian stine sturla sunniva susanne svein sverre
synnøve
tarjei tariq terje theodor therese thea thomas thor tiril tobias tomasz tonje torbjørn tord
torgeir torild toril torill tormod torstein trine trond trude trym turid tuva
ulrik ulrikke unni
vebjørn vegard veronica vetle vibeke victor vidar viktor
wenche william
ylva yngve yusuf
zainab
øystein øyvind ørjan
åshild
""".split())

# Names that are also Norwegian words, such as "per" (each), "liv" (life) and "hans" (his).
# They count only when written with a capital letter and not at the start of a sentence.
AMBIGUOUS_NAMES = set("""
are ask aurora bjørn bo dag eli even finn frank gro hans iver jo kai lill lin line lise liv
mai max mette odd per rune siv sol stein stig storm tom tone tor tore vilde åse
""".split())

# Surnames common enough that one alone points at a person.
SURNAMES = set("""
andersen andreassen berntsen eriksen fredriksen gundersen halvorsen hansen henriksen iversen
jacobsen jakobsen jensen johannessen johansen johnsen jørgensen karlsen khan knutsen
kristoffersen larsen martinsen mathisen nguyen nilsen olsen paulsen pedersen pettersen
rasmussen svendsen sørensen
""".split())

NAMES = FIRST_NAMES | AMBIGUOUS_NAMES | SURNAMES

# Words that make the name before them part of a place: Karl Johans gate, Ola Narr-parken.
PLACE_WORDS = set("""
allé alle alléen bakke bakken brygge bryggen bru brua broen gate gata gaten gård gården hage
hagen hall hallen holdeplass hotell kai kaia kirke kirken minne park parken plass plassen
senter senteret skole skolen stasjon stasjonen sykehus sykehuset terminal terminalen torg torget
vei veien veg vegen vel
""".split())
# The same words at the end of a compound such as "Johangata" or "Olavsplassen".
PLACE_ENDINGS = tuple(sorted(PLACE_WORDS - {"kai", "vel", "bru", "hage", "hagen", "minne", "hall", "gård"}, key=len, reverse=True))

# Titles that turn a name into a statue, street or hospital: Kong Olav, St. Olavs hospital.
PLACE_TITLES = {"kong", "dronning", "prins", "prinsesse", "kronprins", "kronprinsesse", "st", "sankt"}

# Well-known places that are named after people but not covered by the rules above.
BUILTIN_PLACES = (
    "Karl Johan", "Olav Tryggvason", "Christian IV", "Haakon VII", "Olav Kyrre", "Ola Narr",
    "Kong Oscar", "St. Hanshaugen", "St. Olav", "Henrik Ibsen", "Edvard Munch",
)

PHONE = re.compile(r"(?<![\d+.])(?:\+|00)?(?:47[ -]?)?(?:\d[ -]?){7}\d(?![\d.])")
PLATE = re.compile(r"(?<![^\W\d_])(?!kl|nr|ca)[A-ZÆØÅ]{2}[ -]?\d{4,5}(?!\d)", re.IGNORECASE)
EMAIL = re.compile(r"[\w.+-]+@[\w-]+(?:\.[\w-]+)+")
HANDLE = re.compile(r"(?<![\w@])@[\w.]{2,}")
WORD = re.compile(r"[^\W\d_]+")
ROMAN = re.compile(r"^[IVX]+s?$")
SENTENCE_END = ".!?:;\n\"«»–-"


def _key(token: str) -> str:
    """Compares names without case and possessive s: "Johans" is "johan"."""
    folded = token.casefold()
    return folded[:-1] if len(folded) > 3 and folded.endswith("s") else folded


def _name_of(token: str) -> str | None:
    folded = token.casefold()
    if folded in NAMES:
        return folded
    if len(folded) > 3 and folded.endswith("s") and folded[:-1] in NAMES:
        return folded[:-1]
    return None


class NameFilter:
    def __init__(self, place_names: Iterable[str] = ()) -> None:
        self.place_prefixes: set[str] = set()  # Every start of two words or more of a known place.
        for name in (*BUILTIN_PLACES, *place_names):
            self.add_place(name)

    def add_place(self, name: str) -> None:
        tokens = [_key(token) for token in WORD.findall(name)]
        for length in range(2, len(tokens) + 1):
            self.place_prefixes.add(" ".join(tokens[:length]))

    def problems(self, text: str) -> list[str]:
        """What in the text may identify a person, as short Norwegian phrases; empty when nothing does."""
        found: list[str] = []
        if EMAIL.search(text):
            found.append("e-postadresse")
            text = EMAIL.sub(" ", text)
        if HANDLE.search(text):
            found.append("brukernavn fra sosiale medier")
        if PHONE.search(text):
            found.append("telefonnummer")
        if PLATE.search(text):
            found.append("bilnummer")
        names = [match.group() for match in self._names(text)]
        found += [f"navn: {', '.join(dict.fromkeys(names))}"] if names else []
        return found

    def _names(self, text: str) -> Iterable[re.Match[str]]:
        matches = list(WORD.finditer(text))
        tokens = [match.group() for match in matches]
        for index, match in enumerate(matches):
            token = match.group()
            name = _name_of(token)
            if not name:
                continue
            capital = token[0].isupper()
            shouting = token.isupper() and len(token) > 1
            initial = not text[: match.start()].rstrip() or text[: match.start()].rstrip()[-1] in SENTENCE_END
            if name in AMBIGUOUS_NAMES:
                if not capital or initial or shouting:
                    continue
            elif not capital and len(name) < 4:
                continue  # Short lower-case names such as "ole" and "ida" are left alone.
            if self._is_place(tokens, index):
                continue
            yield match

    def _is_place(self, tokens: list[str], index: int) -> bool:
        if index and _key(tokens[index - 1]) in PLACE_TITLES:
            return True
        # Karl Johans gate, Olav Vs gate, Kirsten Flagstads plass: capitalised words up to a place word.
        for following in tokens[index + 1 : index + 4]:
            folded = following.casefold()
            if folded in PLACE_WORDS or (len(folded) > 4 and folded.endswith(PLACE_ENDINGS)):
                return True
            if not (following[0].isupper() or ROMAN.match(following)):
                break
        # A run of words around the name that starts a known place, such as a stop name.
        keys = [_key(token) for token in tokens]
        for start in range(max(0, index - 5), index + 1):
            for end in range(max(index, start + 1), min(len(keys), start + 6)):
                if " ".join(keys[start : end + 1]) in self.place_prefixes:
                    return True
        return False
