"""Bills from the mailbox and the meter's curve from Datadis: looked for on their own, and never twice."""

import json
from datetime import date
from email.message import EmailMessage

import pytest
from aiohttp import web
from atalaya_server import bill_mail
from atalaya_server.bill_mail import Mailbox, documents, tells_a_bill, words
from atalaya_server.bill_reader import read_answer
from atalaya_server.bills import Bills
from atalaya_server.datadis import Datadis, months_back, parse_curve
from test_bills import told


def letter(sender="avisos@mail.energiaxxi.com", text="Tu factura: 48,40 €", pdf=None, html=None):
    message = EmailMessage()
    message["From"], message["Subject"] = f"Compañía <{sender}>", "Nueva factura"
    message.set_content(text)
    if html:
        message.add_alternative(html, subtype="html")
    if pdf:
        message.add_attachment(pdf, maintype="application", subtype="octet-stream", filename="Factura.PDF")
    return message


class FakeIMAP:
    """As much of an IMAP server as the mailbox uses, remembering how it was opened."""

    def __init__(self, letters, validity=b"7"):
        self.letters, self.validity, self.opened, self.fetched = letters, validity, [], []

    def login(self, _user, password):
        if password != "ok":  # noqa: S105 - the fake one's
            raise bill_mail.imaplib.IMAP4.error("no")

    def select(self, folder, readonly=False):
        self.opened.append((folder, readonly))
        return "OK", [b"1"]

    def response(self, _code):
        return "UIDVALIDITY", [self.validity]

    def uid(self, command, *args):
        if command == "SEARCH":
            return "OK", [" ".join(str(uid) for uid in self.letters).encode()]
        uid, what = int(args[0]), args[1]
        assert "PEEK" in what  # never marks a message as read
        raw = self.letters[uid].as_bytes()
        if "HEADER" not in what:
            self.fetched.append(uid)
        return "OK", [(f"{uid} (UID {uid} RFC822.SIZE {len(raw)}".encode(), raw), b")"]

    def logout(self):
        pass


def box(imap, folder="INBOX", path=None, word="ok"):
    return Mailbox("mail.test", "casa", word, folder, path, connect=lambda: imap)


class Reader:
    def __init__(self, *answers):
        self.answers, self.asked = list(answers), []

    async def __call__(self, document, mime):
        self.asked.append((document, mime))
        answer = self.answers.pop(0)
        if isinstance(answer, Exception):
            raise answer
        return read_answer(answer)


async def test_new_bills_come_from_the_mailbox_once(tmp_path):
    imap = FakeIMAP(
        {
            3: letter("ofertas@tienda.com"),
            5: letter(pdf=b"%PDF-1 luz"),
            8: letter(html="<style>x{}</style><p>Factura</p><td>Importe a pagar:&nbsp;48,40&euro;</td>"),
        }
    )
    bills, seen = Bills(tmp_path / "bills.json"), []
    read = Reader(told(), told("gas", m3=None, factor=None, reading_start=None, reading_end=None))
    mailbox = box(imap, path=tmp_path / "mail.json")
    assert await mailbox.check(bills, read, seen.append) == 2
    assert imap.opened == [('"INBOX"', True)] and imap.fetched == [5, 8]  # the shop's was not even opened
    assert read.asked[0] == (b"%PDF-1 luz", "application/pdf")
    assert read.asked[1][1] == "text/plain" and "48,40€" in read.asked[1][0] and "x{}" not in read.asked[1][0]
    assert [b["source"] for b in bills.bills] == ["pdf", "mail"] and len(seen) == 2 and mailbox.error is None
    again = box(imap, path=tmp_path / "mail.json")  # after a restart
    assert again.uid == 8 and again.found == 2 and await again.check(bills, Reader(), seen.append) == 0


async def test_in_a_folder_of_its_own_every_message_counts():
    imap = FakeIMAP({1: letter("gerard@example.com", pdf=b"%PDF-1")})
    assert await box(imap, "Facturas").check(Bills(None), Reader(told()), lambda _b: None) == 1
    assert await box(imap).check(Bills(None), Reader(), lambda _b: None) == 0


async def test_a_wrong_password_is_not_tried_again():
    tries = []
    mailbox = box(FakeIMAP({}), word="bad")
    connect = mailbox._connect
    mailbox._connect = lambda: tries.append(1) or connect()
    for _ in range(3):
        await mailbox.check(Bills(None), Reader(), lambda _b: None)
    assert mailbox.error == "refused" and len(tries) == 1 and "bad" not in json.dumps(mailbox.describe())


async def test_a_message_the_model_fails_on_is_asked_again_but_not_for_ever():
    imap = FakeIMAP({1: letter(pdf=b"%PDF-1"), 2: letter(pdf=b"%PDF-2")})
    mailbox, bills = box(imap), Bills(None)
    failing = Reader(*[RuntimeError("no network")] * bill_mail.MAX_TRIES, told())
    for _ in range(bill_mail.MAX_TRIES - 1):
        assert await mailbox.check(bills, failing, lambda _b: None) == 0 and mailbox.uid == 0
    assert mailbox.error == "no network"
    assert await mailbox.check(bills, failing, lambda _b: None) == 1 and mailbox.uid == 2 and mailbox.error is None


def test_what_a_message_says():
    assert tells_a_bill(words(letter())) and not tells_a_bill("Tu factura ya está disponible")
    assert not documents(letter(pdf=b"MZ not a pdf"))
    sender = bill_mail.SENDERS.search
    assert sender("a@endesaonline.com") and sender("a@info.aiguesdebarcelona.cat")
    assert not sender("a@endesaonline.com.evil.net") and not sender("a@notendesa.com")


def curve(day, hours=24, kwh=0.5):
    return [
        {"date": day, "time": f"{h:02d}:00", "consumptionKWh": kwh, "obtainMethod": "Real"} for h in hours_of(hours)
    ]


def hours_of(count):
    return range(1, count + 1)


def test_only_whole_days_of_the_curve_are_kept():
    answer = {"timeCurve": [*curve("2026/12/01"), *curve("2026/12/02", 9), {"date": "x"}]}
    assert parse_curve(answer) == {"2026-12-01": [0.5] * 24}
    assert parse_curve(None) == {} and parse_curve({"timeCurve": None}) == {}
    assert months_back(date(2026, 1, 15))[:2] == ["2026/01", "2025/12"]


@pytest.fixture
async def distributor(aiohttp_server):
    app, app_state = web.Application(), {"asked": [], "logins": 0, "status": 200}

    async def login(request):
        app_state["logins"] += 1
        form = await request.post()
        if form["password"] != "ok":
            return web.json_response({"message": "Bad credentials"}, status=500)
        return web.Response(text="token")

    async def supplies(_request):
        old = {"cups": "ES1", "validDateFrom": "2020/01/01", "validDateTo": "2024/01/01", "pointType": 5}
        new = {"cups": "ES2", "validDateFrom": "2026/10/05", "validDateTo": "", "pointType": 5}
        return web.json_response({"supplies": [{**s, "distributorCode": "2"} for s in (old, new)]})

    async def consumption(request):
        assert request.headers["Authorization"] == "Bearer token" and request.query["cups"] == "ES2"
        app_state["asked"].append(request.query["startDate"])
        if app_state["status"] != 200:
            return web.Response(status=app_state["status"])
        return web.json_response({"timeCurve": curve(request.query["startDate"] + "/02")})

    app.router.add_post("/nikola-auth/tokens/login", login)
    app.router.add_get("/api-private/api/get-supplies-v2", supplies)
    app.router.add_get("/api-private/api/get-consumption-data-v2", consumption)
    server = await aiohttp_server(app)
    return str(server.make_url("")).rstrip("/"), app_state


async def test_the_curve_is_asked_for_month_by_month_and_once_a_day(distributor, tmp_path):
    host, state = distributor
    now = [1_797_000_000.0]  # 2026-12-11
    path, today = tmp_path / "datadis.json", date(2026, 12, 11)
    meter = Datadis("nif", "ok", path, host=host, clock=lambda: now[0], pause=0)
    told_of = []
    meter.on_change = lambda: told_of.append(1)
    assert await meter.check(today) == 3 and state["asked"] == ["2026/12", "2026/11", "2026/10"]
    assert meter.kwh() == {"2026-10-02": 12.0, "2026-11-02": 12.0, "2026-12-02": 12.0} and told_of == [1]
    meter = Datadis("nif", "ok", path, host=host, clock=lambda: now[0], pause=0)
    assert await meter.check(today) == 0 and len(state["asked"]) == 3 and state["logins"] == 1
    now[0] += 25 * 3600
    await meter.check(date(2026, 12, 12))
    assert state["asked"][3:] == ["2026/12", "2026/11"]  # October is over and complete
    assert path.stat().st_mode & 0o777 == 0o600 and "ok" not in json.loads(path.read_text())


async def test_datadis_that_refuses_is_left_alone(distributor):
    host, state = distributor
    wrong = Datadis("nif", "bad", host=host, pause=0)
    for _ in range(3):
        await wrong.check()
    assert wrong.error == "refused" and state["logins"] == 1
    state["status"] = 429
    busy = Datadis("nif", "ok", host=host, pause=0)
    await busy.check(date(2026, 12, 11))
    assert busy.error == "quota" and len(state["asked"]) == 1
    assert not Datadis("", "").enabled and await Datadis("", "").check() == 0


def test_the_night_says_what_is_always_on():
    meter = Datadis("nif", "ok")
    meter.days = {f"2026-12-{d:02d}": [0.4, 0.2, 0.15, 0.15, 0.18, 0.2, *[0.9] * 18] for d in range(1, 11)}
    assert meter.night_w() == 150
