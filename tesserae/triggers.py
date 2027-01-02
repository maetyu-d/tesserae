"""Sections triggered from outside, over OSC: the messages, what they ask for, and the ear that hears them.

    /tesserae/section Below            by name, or by number from the left: /tesserae/section 2
    /tesserae/section Below 2          its second playing in the form
    /tesserae/section Below now once   in its own way this time: any of the words in WORDS
    /tesserae/section/Below            the same with the name in the address, for what sends only a number or nothing
    /tesserae/play, /tesserae/stop

A section may also answer to an address of its own."""
import re
import socket
import struct
from dataclasses import dataclass

PORT = 57130
PREFIX = "/tesserae"
FLOOD = 256             # the most messages that wait to be looked at

# how each choice is kept, and what it is called
STARTS = {"now": "Immediately", "beat": "On the next beat", "bar": "On the next bar", "end": "When the section playing ends"}
THENS = {"loop": "Loop until the next trigger", "on": "Play once, then carry on with the song",
         "back": "Play once, then go back to where the song was", "stop": "Play once, then stop"}
AGAINS = {"restart": "Start it again", "keep": "Leave it playing"}
CHOICES = {"start": STARTS, "then": THENS, "again": AGAINS}
USUAL = {"start": "bar", "then": "loop", "again": "restart"}

# what a message may say, and which choice that is
WORDS = {"now": ("start", "now"), "immediately": ("start", "now"), "beat": ("start", "beat"), "bar": ("start", "bar"), "end": ("start", "end"),
         "loop": ("then", "loop"), "on": ("then", "on"), "continue": ("then", "on"), "back": ("then", "back"), "return": ("then", "back"),
         "once": ("then", "stop"), "restart": ("again", "restart"), "keep": ("again", "keep")}


@dataclass(frozen=True)
class Cue:
    """One triggering of a section: which playing of it, and how."""
    section: int            # its id
    visit: int = 0
    start: str = "bar"
    then: str = "loop"
    again: str = "restart"


class Unknown(ValueError):
    """A message that asks for something that is not there. Its words are for the person who sent it."""


def tidy(kept, address=True):
    """The choices in a project file that make sense."""
    kept = kept if isinstance(kept, dict) else {}
    found = {k: kept[k] for k, options in CHOICES.items() if isinstance(kept.get(k), str) and kept[k] in options}
    if address and isinstance(kept.get("address"), str) and own_address(kept["address"]) and not reserved(own_address(kept["address"])):
        found["address"] = own_address(kept["address"])
    return found


def reserved(address):
    """Whether an address is one of tesserae's own, which no section can take."""
    return (address.casefold() + "/").startswith(PREFIX + "/")


def own_address(text):
    """An address as OSC has it: one slash first, and none of the characters that it gives a meaning to."""
    text = re.sub(r"[\s#*,?\[\]{}\x00-\x1f]+", "_", text.strip()).strip("/")
    return "/" + text if text else ""


def cue_for(project, section, visit=0, **this_time):
    """How a section plays when it is triggered: as the message says, or as it does itself, or as the song's do."""
    how = {**USUAL, **project.cue, **section.cue, **this_time}
    return Cue(section.id, visit, how["start"], how["then"], how["again"])


def plain(name):
    """A name as it is matched: whatever its case, with a space, a hyphen and an underscore alike."""
    return re.sub(r"[\s_-]+", " ", str(name)).strip().casefold()


def address_of(section):
    """The address that plays a section, with nothing after it."""
    return section.cue.get("address") or f"{PREFIX}/section{own_address(section.name)}"


def named(project, name):
    return next((s for s in project.sections if s.name == name), None) or \
        next((s for s in project.sections if plain(s.name) == plain(name)), None)


def understand(project, address, args):
    """What a message asks for: ("play",), ("stop",), ("section", the section, a Cue), or None for one that asks for
    nothing, such as a button let go. Raises Unknown if it makes no sense here."""
    address = "/" + address.strip("/")
    own = next((s for s in project.sections if s.cue.get("address") == address), None)
    low = address.casefold()
    if own is None and low in (PREFIX + "/play", PREFIX + "/stop"):
        return None if released(args) else (low.rsplit("/", 1)[1],)
    visit, args = 0, list(args)
    if own is not None or low.startswith(PREFIX + "/section/"):
        if released(args):
            return None
        section, words = own, [a for a in args if isinstance(a, str)]      # a button's 1 says nothing more
        if own is None:
            name = address[len(PREFIX + "/section/"):]
            section = by_path(project, name)
            if section is None and re.search(r"/\d+$", name):
                name, number = name.rsplit("/", 1)
                section, visit = by_path(project, name), int(number) - 1
            if section is None:
                raise Unknown(f"there is no section called {name}")
    elif low == PREFIX + "/section":
        if not args:
            raise Unknown("it does not say which section")
        which, *rest = args
        section = named(project, which) if isinstance(which, str) else None
        if section is None:
            section = by_number(project, which)
        if section is None:
            raise Unknown(f"there is no section called {which}" if isinstance(which, str) else f"there is no section {which:g}")
        words = []
        for arg in rest:
            try:
                visit = int(float(arg)) - 1
            except (TypeError, ValueError, OverflowError):      # not a number, or not one that counts
                if not isinstance(arg, str):
                    raise Unknown("it says to play the section a number of times that is no number") from None
                words.append(arg)
    else:
        raise Unknown("it is not one that tesserae or a section answers to")
    how = {}
    for word in " ".join(words).casefold().split():
        if word not in WORDS:
            raise Unknown(f"{word} is not a way to play a section: use " + ", ".join(WORDS))
        kind, choice = WORDS[word]
        how[kind] = choice
    return "section", section, cue_for(project, section, max(visit, 0), **how)


def by_path(project, name):
    return named(project, name) or next((s for s in project.sections if own_address(s.name) == "/" + name), None) or by_number(project, name)


def by_number(project, number):
    try:
        at = float(number)
    except (TypeError, ValueError):
        return None
    return project.sections[int(at) - 1] if at == at and 1 <= at < len(project.sections) + 1 else None


def released(args):
    """Whether this is a button or a toggle going back to nothing: it sends 0, or false."""
    return bool(args) and not isinstance(args[0], str) and not args[0]


# -- the messages ----------------------------------------------------------------
def read(data, depth=0):
    """The messages in a packet: [(address, arguments)]. A bundle's are all taken at once. Raises ValueError if it is not OSC."""
    try:
        if data.startswith(b"#bundle\0"):
            found, at = [], 16
            while at < len(data) and depth < 8:
                size = struct.unpack_from(">i", data, at)[0]
                if size <= 0 or at + 4 + size > len(data):
                    raise ValueError("a bundle that is cut short")
                found += read(data[at + 4:at + 4 + size], depth + 1)
                at += 4 + size
            return found
        address, at = text(data, 0)
        if not address.startswith("/"):
            raise ValueError("not an OSC message")
        if at >= len(data):             # some senders leave out the types when there is nothing to say
            return [(address, [])]
        tags, at = text(data, at)
        if not tags.startswith(","):
            raise ValueError("not an OSC message")
        args = []
        for tag in tags[1:]:
            if tag in "sS":
                value, at = text(data, at)
            elif tag == "b":
                size = struct.unpack_from(">i", data, at)[0]
                if size < 0 or at + 4 + size > len(data):
                    raise ValueError("a blob that is cut short")
                value, at = None, at + 4 + (size + 3 & ~3)
            elif tag in "TFNI[]":
                value = {"T": True, "F": False, "I": True}.get(tag)
            elif tag in "ifhdtcrm":
                kind = {"i": ">i", "f": ">f", "h": ">q", "d": ">d", "t": ">Q"}.get(tag, ">i")
                value = struct.unpack_from(kind, data, at)[0]
                at += struct.calcsize(kind)
            else:
                raise ValueError(f"an argument of a kind that is not known: {tag}")
            if value is not None:
                args.append(value)
        return [(address, args)]
    except (struct.error, UnicodeDecodeError, IndexError) as e:
        raise ValueError("not an OSC message") from e


def text(data, at):
    end = data.find(b"\0", at)
    end = len(data) if end < 0 else end
    return data[at:end].decode("utf8"), end + 4 & ~3


class Ear:
    """Listens on a port. Nothing is done until `heard` is asked, which the window does many times a second."""

    def __init__(self, port=PORT, network=False):
        """network: whether other computers are listened to, or this one only."""
        self.port, self.network, self.socks, self.waiting = port, network, [], []
        for family, place in ((socket.AF_INET, "0.0.0.0" if network else "127.0.0.1"), (socket.AF_INET6, "::" if network else "::1")):
            try:
                sock = socket.socket(family, socket.SOCK_DGRAM)
            except OSError:
                continue
            try:
                if family == socket.AF_INET6:
                    sock.setsockopt(socket.IPPROTO_IPV6, socket.IPV6_V6ONLY, 1)
                sock.bind((place, self.port))
                sock.setblocking(False)
            except OSError:
                sock.close()
                if family == socket.AF_INET:
                    raise
                continue            # a computer without the newer kind of address is heard on the older
            self.port = sock.getsockname()[1]
            self.socks.append(sock)

    def heard(self, most=16):
        """What has come since it was last asked, in order: [(address, arguments)], or (None, what is wrong) for a packet
        that is not OSC. A flood is taken a few at a time, so that the song plays on, and lost if it does not let up."""
        for sock in self.socks:
            for _ in range(most):
                if len(self.waiting) >= FLOOD:
                    break
                try:
                    data = sock.recv(65536)
                except OSError:
                    break
                try:
                    self.waiting += read(data)[:FLOOD]
                except ValueError as e:
                    self.waiting.append((None, str(e)))
        found, self.waiting = self.waiting[:most], self.waiting[most:FLOOD]
        return found

    def close(self):
        for sock in self.socks:
            sock.close()
        self.socks = []


def this_computer():
    """The address that others on the network know this computer by, or "". Nothing is sent to find it."""
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as sock:
        try:
            sock.connect(("192.0.2.1", 9))
            return sock.getsockname()[0]
        except OSError:
            return ""
