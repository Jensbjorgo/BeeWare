from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest
import zipfile


ROOT = Path(__file__).resolve().parents[1]

# Starts the real server on a free port and gives each snippet a small HTTP client.
HTTP_PRELUDE = """
import http.client, json, threading, time
import server
httpd = server.AppServer(("127.0.0.1", 0), server.AppHandler)
threading.Thread(target=httpd.serve_forever, daemon=True).start()

def request(method, path, body=None, headers=None):
    connection = http.client.HTTPConnection("127.0.0.1", httpd.server_address[1])
    raw = body if isinstance(body, str) or body is None else json.dumps(body)
    connection.request(method, path, body=raw, headers={"Content-Type": "application/json", **(headers or {})})
    response = connection.getresponse()
    payload = response.read()
    cookies = response.headers.get_all("Set-Cookie") or []
    connection.close()
    return response.status, json.loads(payload) if payload.startswith(b"{") else None, cookies

def session(cookies):
    return {"Cookie": cookies[0].split(";")[0]}

def sql(query, *args):
    with server.store._write() as db:
        return db.execute(query, args).fetchall()
"""


def run_in_copy(test, code, data=None):
    with tempfile.TemporaryDirectory() as directory:
        target = Path(directory)
        shutil.copy(ROOT / "server.py", target / "server.py")
        shutil.copy(ROOT / "moderation.py", target / "moderation.py")
        shutil.copytree(ROOT / "web", target / "web")
        shutil.copytree(ROOT / "admin", target / "admin")
        (target / "data").mkdir()
        for name, text in (data or {}).items():
            (target / "data" / name).write_text(text, encoding="utf-8")
        result = subprocess.run(
            [sys.executable, "-c", HTTP_PRELUDE + code],
            cwd=target, capture_output=True, text=True,
        )
        test.assertEqual(result.returncode, 0, result.stderr)


class FreshCheckoutTests(unittest.TestCase):
    def test_startup_without_local_data_and_auth_lifecycle(self):
        run_in_copy(self, """
assert server.transit_data.search_stops('sentrum') == []
assert server.transit_data.search_routes('') == []
assert server.transit_data.find_nearby_stops(58.15, 8.0) == []
assert server.store.list_sightings() == []
auth = server.store
auth.create_user('tester', 'test-password')
assert auth.authenticate('tester', 'wrong') is None
assert auth.authenticate('tester', 'test-password') == {'username': 'tester'}
token = auth.create_session('tester')
assert auth.get_session_user(token) == {'username': 'tester'}
auth.delete_session(token)
assert auth.get_session_user(token) is None
assert sql("SELECT * FROM sessions WHERE token = ?", token) == []
""")

    def test_gtfs_search_and_nearest_stop(self):
        # A byte order mark, bad coordinates and short rows must not stop the server.
        partial = "".join(f"p{i},Sentrum park {i},58.1,8.1\n" for i in range(12))
        stops = f"\ufeffstop_id,stop_name,stop_lat,stop_lon\n{partial}1,Sentrum,58.15,8.0\nbad,Inf,inf,8\nnan,NaN,nan,8\nshort,Kort\n"
        run_in_copy(self, """
data = server.transit_data
assert sorted(data.stops_by_id) == sorted([*(f"p{i}" for i in range(12)), "1"])
assert data.search_stops('sentrum')[0]['id'] == '1'  # The exact name beats 12 partial matches.
assert data.search_routes('10')[0]['long_name'] == 'Sentrum'
assert data.search_routes('fly')[0]['label'] == 'Flybuss'
assert data.find_nearby_stops(58.15, 8.0)[0]['distance_m'] == 0
""", data={
            "stops.txt": stops,
            "routes.txt": "\ufeffroute_id,route_short_name,route_long_name\n1,10,Sentrum\n2,,Flybuss\n",
        })


    def test_national_feed_with_stations_platforms_and_agencies(self):
        # Entur's feed for all of Norway: stations (type 1) group their platforms (type 0).
        stops = """stop_id,stop_name,stop_lat,stop_lon,location_type,parent_station,platform_code,vehicle_type
NSR:StopPlace:1,Jernbanetorget,59.9115,10.7500,1,,,1
NSR:Quay:11,Jernbanetorget,59.9110,10.7510,0,NSR:StopPlace:1,A,1
NSR:Quay:12,Jernbanetorget,59.9120,10.7490,0,NSR:StopPlace:1,B,1
NSR:Entrance:9,Inngang,59.9111,10.7511,2,NSR:StopPlace:1,,
NSR:StopPlace:2,Sentrum,63.4305,10.3951,1,,,3
NSR:Quay:21,Sentrum,63.4300,10.3950,0,NSR:StopPlace:2,,3
NSR:StopPlace:3,Sentrum,59.9130,10.7400,1,,,3
NSR:StopPlace:4,Sentrum,59.9131,10.7402,1,,,0
NSR:StopPlace:5,Lørenskog sentrum,59.9270,10.9550,1,,,3
NSR:StopPlace:6,Sentrumsgården,59.9135,10.7410,1,,,3
NSR:StopPlace:7,Sentrum fergeleie,59.2000,10.4000,1,,,4
NSR:StopPlace:8,Å,68.7836,17.7842,1,,,3
"""
        routes = """route_id,agency_id,route_short_name,route_long_name
RUT:Line:31,RUT,31,Tonsenhagen - Snaroya
ATB:Line:31,ATB,31,Lade - Tiller
RUT:Line:310,RUT,310,Ski - Oslo
AKT:Line:1,AKT,48,Høllen - Nodelandsheia
AKT:Line:2,AKT,48,Tangvall - Hortemo
AKT:Line:3,AKT,48,Tangvall - Hortemo
"""
        # Which lines stop where, as update_data.py writes it. AKT:Line:3 is listed as AKT:Line:2.
        stop_routes = """stop_id,route_id
NSR:StopPlace:1,RUT:Line:31
NSR:StopPlace:2,ATB:Line:31
NSR:StopPlace:5,AKT:Line:3
NSR:StopPlace:5,GONE:Line:1
"""
        agencies = "agency_id,agency_name\nRUT,Ruter\nATB,AtB\nAKT,Agder\n"
        run_in_copy(self, """
data = server.transit_data
assert sorted(data.stops_by_id) == [f"NSR:StopPlace:{i}" for i in range(1, 9)]
assert [s["id"] for s in data.search_stops("jernbanetorget")] == ["NSR:StopPlace:1"]
trondheim, oslo = (63.43, 10.39), (59.91, 10.75)
# Exact names first, then names with a word starting "sentrum" by distance, then the rest.
# The bus and tram stations named Sentrum, metres apart, are different stops and both show.
found = data.search_stops("sentrum", oslo)
assert [s["id"] for s in found] == [
    "NSR:StopPlace:4", "NSR:StopPlace:3", "NSR:StopPlace:2", "NSR:StopPlace:6", "NSR:StopPlace:5", "NSR:StopPlace:7",
], found
assert [s["mode"] for s in found[:2]] == ["trikk", "buss"], found
assert [s["id"] for s in data.search_stops("sentrum", trondheim)][:3] == [
    "NSR:StopPlace:2", "NSR:StopPlace:4", "NSR:StopPlace:3",
]
assert "distance_m" not in data.search_stops("sentrum")[0]
# With a position, a station is found at its platform closest to that position.
near_b = data.search_stops("jernbanetorget", (59.9121, 10.7489))[0]
assert (near_b["lat"], near_b["lon"], near_b["distance_m"]) == (59.9120, 10.7490, 12), near_b
assert (data.search_stops("jernbanetorget")[0]["lat"], data.stops_by_id["NSR:StopPlace:1"]["lat"]) == (59.9115, 59.9115)
# One letter finds only a stop with exactly that name.
assert [s["id"] for s in data.search_stops("å")] == ["NSR:StopPlace:8"]
assert data.search_stops("s") == []
# Distances go to the nearest platform, not the station's centre or an entrance.
nearest = data.find_nearby_stops(59.9110, 10.7510)
assert [(s["id"], s["distance_m"]) for s in nearest[:1]] == [("NSR:StopPlace:1", 0)], nearest
assert [s["id"] for s in data.find_nearby_stops(59.9130, 10.7400)][:1] == ["NSR:StopPlace:3"]
labels = [r["label"] for r in data.search_routes("31")]
assert labels == ["31 Lade - Tiller · AtB", "31 Tonsenhagen - Snaroya · Ruter", "310 Ski - Oslo · Ruter"], labels
# Every word must match, so a line number and an operator narrow the list together.
assert [r["label"] for r in data.search_routes("31 ruter")] == ["31 Tonsenhagen - Snaroya · Ruter", "310 Ski - Oslo · Ruter"]
assert [r["label"] for r in data.search_routes("31 · AtB")] == ["31 Lade - Tiller · AtB"]
assert data.search_routes(" ") == []
# A report names the line by number and operator, or in full where one operator has two line 48s.
assert [r["value"] for r in data.search_routes("31")] == ["31 · AtB", "31 · Ruter", "310 · Ruter"]
assert [r["value"] for r in data.search_routes("48")] == ["48 Høllen - Nodelandsheia · Agder", "48 Tangvall - Hortemo · Agder"]
items = request("GET", "/api/stops/search?q=sentrum&lat=63.43&lon=10.39")[1]["items"]
assert items[0]["id"] == "NSR:StopPlace:2" and items[0]["distance_m"] == 250, items  # To platform 21.
assert request("GET", "/api/stops/search?q=sentrum&lat=nan&lon=10")[0] == 200
# Lines stopping near the report come first: line 31 by Jernbanetorget is Ruter's, in Trondheim AtB's.
assert [r["value"] for r in data.search_routes("31", oslo)] == ["31 · Ruter", "31 · AtB", "310 · Ruter"]
assert [r["value"] for r in data.search_routes("31", trondheim)] == ["31 · AtB", "31 · Ruter", "310 · Ruter"]
assert [r["value"] for r in data.search_routes("48", (59.9270, 10.9550))][0] == "48 Tangvall - Hortemo · Agder"
assert [r["value"] for r in data.search_routes("ruter 3", trondheim)] == ["31 · Ruter", "310 · Ruter"]
items = request("GET", "/api/routes?q=31&lat=63.43&lon=10.39")[1]["items"]
assert [r["value"] for r in items] == ["31 · AtB", "31 · Ruter", "310 · Ruter"], items
""", data={"stops.txt": stops, "routes.txt": routes, "agency.txt": agencies, "stop_routes.txt": stop_routes})


class UpdateDataTests(unittest.TestCase):
    def test_lines_count_at_the_station_where_they_stop(self):
        sys.path.insert(0, str(ROOT))
        import update_data

        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "feed.zip"
            with zipfile.ZipFile(path, "w") as feed:
                feed.writestr("stops.txt", "\ufeffstop_id,parent_station\nS,\nQ1,S\nQ2,S\nX,\n")
                feed.writestr("trips.txt", "route_id,trip_id\nL1,T1\nL2,T2\n")
                # T1 passes X without stopping; T3 belongs to no known trip.
                feed.writestr(
                    "stop_times.txt",
                    "trip_id,stop_id,pickup_type,drop_off_type\nT1,Q1,,\nT1,X,1,1\nT2,Q2,0,1\nT2,X,,\nT3,X,,\n",
                )
            with zipfile.ZipFile(path) as feed:
                self.assertEqual(update_data.stop_routes(feed), [("S", "L1"), ("S", "L2"), ("X", "L2")])


class RegressionTests(unittest.TestCase):
    def test_concurrent_writes_keep_every_report_and_user(self):
        run_in_copy(self, """
from concurrent.futures import ThreadPoolExecutor
def report(i):
    server.store.add_sighting({"id": str(i), "lat": 58, "lon": 8, "route": "", "note": "", "reporter": "Anonym",
                               "owner": None, "created_at": time.time(), "stop_id": "", "stop_name": "",
                               "distance_to_stop_m": None})
def register(i):
    try:
        server.store.create_user("same", f"password-{i}")
        return True
    except ValueError:
        return False
# result() re-raises any error from a worker thread, so a crash cannot pass unnoticed.
with ThreadPoolExecutor(60) as pool:
    results = [job.result() for job in [pool.submit(f, i) for i in range(30) for f in (report, register)]]
assert len(server.store.list_sightings()) == 30
assert results.count(True) == 1, results
assert sum(bool(server.store.authenticate("same", f"password-{i}")) for i in range(30)) == 1

# Other processes share the database file.
child = "import server, time\\nfor i in range(20): server.store.add_sighting(%r | {'id': f'%s-{i}'})"
fields = {"lat": 58, "lon": 8, "route": "", "note": "", "reporter": "Anonym", "owner": None,
          "created_at": time.time(), "stop_id": "", "stop_name": "", "distance_to_stop_m": None}
import subprocess, sys
children = [subprocess.Popen([sys.executable, "-c", child % (fields, n)]) for n in range(3)]
assert [c.wait() for c in children] == [0, 0, 0]
assert len(server.store.list_sightings()) == 90

# Ten accounts liking the same report at once, twice each, give exactly ten likes and 100 XP.
for i in range(10):
    sql("INSERT INTO users (key, username, salt, password_hash, created_at) VALUES (?, ?, '', '', 0)", f"u{i}", f"u{i}")
sql("UPDATE sightings SET owner = 'same' WHERE id = '0'")
with ThreadPoolExecutor(20) as pool:
    [job.result() for job in [pool.submit(server.store.like_sighting, "0", f"u{i % 10}") for i in range(20)]]
assert {s["id"]: s["likes_count"] for s in server.store.list_sightings()}["0"] == 10
assert server.store.stats("same")["xp"] == 100

# If giving XP fails, the like is rolled back with it.
sql("CREATE TRIGGER no_xp BEFORE UPDATE OF xp ON users BEGIN SELECT RAISE(ABORT, 'no xp'); END")
sql("UPDATE sightings SET owner = 'same' WHERE id = '1'")
try:
    server.store.like_sighting("1", "u0")
    raise AssertionError("the XP update should fail")
except server.sqlite3.IntegrityError:
    pass
assert sql("SELECT * FROM likes WHERE sighting_id = '1'") == []

# If creating the first session fails, the new account is rolled back too.
sql("CREATE TRIGGER no_sessions BEFORE INSERT ON sessions BEGIN SELECT RAISE(ABORT, 'no sessions'); END")
try:
    server.store.create_user("halfway", "secret1")
    raise AssertionError("the session insert should fail")
except server.sqlite3.IntegrityError:
    pass
assert sql("SELECT * FROM users WHERE key = 'halfway'") == []
""")

    def test_bad_requests_are_rejected_without_losing_data(self):
        run_in_copy(self, """
server.RATE_LIMITS["sighting"] = (100, 600)
assert request("POST", "/api/sightings", {"lat": 58.1, "lon": 8, "route": "x" * 500})[0] == 201
assert request("POST", "/api/sightings", '{"lat": 58, "lon": 8, "note": "\\\\ud800"}')[0] == 400
for lat in (91, True, "nan", None, 10 ** 309):
    assert request("POST", "/api/sightings", {"lat": lat, "lon": 8})[0] == 400, lat
assert request("GET", "/api/stops/nearby?lat=nan&lon=8")[0] == 400
assert request("POST", "/api/sightings", "{}", {"Content-Length": "99999"})[0] == 413
assert request("POST", "/api/sightings", "{}", {"Content-Length": "abc"})[0] == 413
assert request("POST", "/api/sightings", '{"lat": 58, "lon": 8}', {"Content-Type": "text/plain"})[0] == 415
assert request("POST", "/api/sightings", {"lat": 58, "lon": 8}, {"Origin": "http://evil.test"})[0] == 403
assert request("POST", "/api/sightings", {"lat": 58, "lon": 8}, {"Origin": "http://["})[0] == 403
server.store.create_user("alice", "secret1")
assert request("POST", "/api/auth/login", '{"username": "alice", "password": "\\\\ud800"}')[0] == 400
assert request("POST", "/api/nothing", {})[0] == 404
items = request("GET", "/api/sightings")[1]["items"]
assert len(items) == 1 and len(items[0]["route"]) == server.ROUTE_MAX
""")

    def test_rate_limits_report_spam_and_login_guessing(self):
        run_in_copy(self, """
server.recent_requests[("login", "gone")].append(0.0)  # An expired client is swept away.
statuses = [request("POST", "/api/sightings", {"lat": 58, "lon": 8})[0] for _ in range(4)]
assert ("login", "gone") not in server.recent_requests
assert statuses == [201, 201, 201, 429], statuses
logins = [request("POST", "/api/auth/login", {"username": "x", "password": "y"})[0] for _ in range(11)]
assert logins[-2:] == [401, 429], logins
# Behind the reverse proxy each client is counted by its own forwarded address.
other = {"X-Forwarded-For": "203.0.113.9"}
assert request("POST", "/api/sightings", {"lat": 58, "lon": 8}, other)[0] == 201
""")

    def test_sessions_are_cleaned_and_secure_behind_https(self):
        run_in_copy(self, """
server.store.create_user("old-user", "secret1")
sql("INSERT INTO sessions VALUES ('old', 'old-user', 0)")
assert server.store.get_session_user("old") is None
server.store.create_session("old-user")
assert sql("SELECT * FROM sessions WHERE token = 'old'") == []
cookies = request("POST", "/api/auth/register", {"username": "tester", "password": "secret1"},
                  {"X-Forwarded-Proto": "https"})[2]
assert cookies and all("Secure" in cookie for cookie in cookies), cookies
assert all("Secure" not in cookie for cookie in request("POST", "/api/auth/logout")[2])
""")

    def test_xp_is_kept_and_likes_need_another_logged_in_user(self):
        run_in_copy(self, """
alice = session(request("POST", "/api/auth/register", {"username": "alice", "password": "secret1"})[2])
bob = session(request("POST", "/api/auth/register", {"username": "bob", "password": "secret1"})[2])
assert request("POST", "/api/auth/register", {"username": "Anonym", "password": "secret1"})[0] == 400
first = request("POST", "/api/sightings", {"lat": 58, "lon": 8}, alice)[1]["id"]
second = request("POST", "/api/sightings", {"lat": 58, "lon": 8}, alice)[1]["id"]
assert first != second
assert request("POST", f"/api/sightings/{first}/like")[0] == 401
assert request("POST", f"/api/sightings/{first}/like", headers=alice)[0] == 400
item = request("POST", f"/api/sightings/{first}/like", headers=bob)[1]["item"]
request("POST", f"/api/sightings/{first}/like", headers=bob)
assert item["likes_count"] == 1 and item["liked_by_me"] and "liked_by" not in item
assert all("liked_by" not in item for item in request("GET", "/api/sightings")[1]["items"])
sql("UPDATE sightings SET created_at = 0")  # Both reports expire ...
assert request("POST", f"/api/sightings/{second}/like", headers=bob)[0] == 404
third = request("POST", "/api/sightings", {"lat": 58, "lon": 8}, alice)[1]["id"]
assert [row["id"] for row in sql("SELECT id FROM sightings")] == [third]  # ... and the next report deletes them; the XP stays.
stats = request("GET", "/api/me", headers=alice)[1]["stats"]
assert stats == {"xp": 10, "level": 2, "likes_received": 1, "sightings_count": 3,
                 "level_start_xp": 10, "next_level_xp": 40}, stats
""")

    def test_xp_progress_bounds_at_level_changes(self):
        run_in_copy(self, """
server.store.create_user("tester", "secret1")
for xp, level, start, next_level in (
    (0, 1, 0, 10), (9, 1, 0, 10), (10, 2, 10, 40), (39, 2, 10, 40),
    (40, 3, 40, 90), (89, 3, 40, 90), (90, 4, 90, 160), (125, 4, 90, 160),
):
    sql("UPDATE users SET xp = ? WHERE key = ?", xp, "tester")
    stats = server.store.stats("tester")
    assert (stats["level"], stats["level_start_xp"], stats["next_level_xp"]) == (level, start, next_level), stats
""")

    def test_owners_delete_and_three_reports_hide_a_sighting(self):
        run_in_copy(self, """
users = {name: session(request("POST", "/api/auth/register", {"username": name, "password": "secret1"})[2])
         for name in ("alice", "bob", "carol")}
users["dave"] = session(request("POST", "/api/auth/register", {"username": "dave", "password": "secret1"}, {"X-Forwarded-For": "10.0.0.2"})[2])
created = request("POST", "/api/sightings", {"lat": 58, "lon": 8}, users["alice"])[1]
spam, own = created["id"], created["mine"]
assert own and not request("GET", "/api/sightings", headers=users["bob"])[1]["items"][0]["mine"]
def visible(name=None):
    return [item["id"] for item in request("GET", "/api/sightings", headers=users.get(name))[1]["items"]]
assert request("POST", f"/api/sightings/{spam}/report")[0] == 401
assert request("POST", f"/api/sightings/{spam}/report", headers=users["alice"])[0] == 400  # She can delete it.
assert request("POST", f"/api/sightings/{spam}/report", headers=users["bob"])[1] == {"ok": True}
assert (visible("bob"), visible("carol"), visible()) == ([], [spam], [spam])  # Hidden for bob at once.
assert request("POST", f"/api/sightings/{spam}/like", headers=users["bob"])[0] == 404
assert request("POST", f"/api/sightings/{spam}/report", headers=users["bob"])[0] == 404
request("POST", f"/api/sightings/{spam}/report", headers=users["carol"])
assert visible() == [spam]
request("POST", f"/api/sightings/{spam}/report", headers=users["dave"])
assert visible() == visible("alice") == []  # Three accounts: hidden for everyone.
kept = request("POST", "/api/sightings", {"lat": 58, "lon": 8}, users["alice"])[1]["id"]
request("POST", f"/api/sightings/{kept}/like", headers=users["bob"])
assert request("POST", f"/api/sightings/{kept}/delete")[0] == 401
assert request("POST", f"/api/sightings/{kept}/delete", headers=users["bob"])[0] == 404  # Not his.
assert request("POST", f"/api/sightings/{kept}/delete", headers=users["alice"])[1] == {"ok": True}
assert visible() == [] and sql("SELECT COUNT(*) FROM likes")[0][0] == 0
assert request("GET", "/api/me", headers=users["alice"])[1]["stats"]["xp"] == 10  # XP given stays.
assert request("POST", "/api/sightings//delete", headers=users["alice"])[0] == 400
""")

    def test_text_naming_a_person_waits_for_a_moderator(self):
        run_in_copy(self, """
alice = session(request("POST", "/api/auth/register", {"username": "alice", "password": "secret1"})[2])
def visible():
    return [item["note"] for item in request("GET", "/api/sightings")[1]["items"]]
# A place named after someone is fine; a person is not, until the user confirms and a moderator approves.
status, item, _ = request("POST", "/api/sightings", {"lat": 59.91, "lon": 10.74, "note": "Slåssing på Karl Johan"}, alice)
assert status == 201 and item["pending"] is False and "status" not in item and "flags" not in item
status, payload, _ = request("POST", "/api/sightings", {"lat": 59.91, "lon": 10.74, "note": "Ola selger ved inngangen"}, alice)
assert status == 422 and payload["needs_confirmation"] and payload["flags"] == ["navn: Ola"], payload
assert visible() == ["Slåssing på Karl Johan"]
status, item, _ = request("POST", "/api/sightings", {"lat": 59.91, "lon": 10.74, "note": "Ola selger ved inngangen",
                                                     "confirm_flagged": True}, alice)
assert status == 201 and item["pending"] is True
assert visible() == ["Slåssing på Karl Johan"]  # Held back, also from its owner.
assert request("GET", "/api/sightings", headers=alice)[1]["items"][0]["note"] == "Slåssing på Karl Johan"
# A typed place is checked too, but a stop picked from the list is not.
status, payload, _ = request("POST", "/api/sightings", {"lat": 59.91, "lon": 10.74, "stop_name": "Hos Kari, ring 98765432"},
                             headers={"X-Forwarded-For": "10.0.0.9"})
assert status == 422 and payload["flags"] == ["telefonnummer", "navn: Kari"], payload
assert sql("SELECT status, flags FROM sightings WHERE note = 'Ola selger ved inngangen'")[0][:] == ("pending", "navn: Ola")
""")

    def test_admins_moderate_sightings_and_ban_users(self):
        run_in_copy(self, """
def register(name, ip):
    return session(request("POST", "/api/auth/register", {"username": name, "password": "secret1"},
                           {"X-Forwarded-For": ip})[2])
admin, bob, carol = register("admin", "10.0.0.1"), register("bob", "10.0.0.2"), register("carol", "10.0.0.3")
assert request("GET", "/api/admin/overview")[0] == 401
assert request("GET", "/api/admin/overview", headers=admin)[0] == 403
assert request("GET", "/api/me", headers=admin)[1]["user"] == {"username": "admin"}
assert server.store.set_admin("Admin", True) and not server.store.set_admin("nobody", True)
assert request("GET", "/api/me", headers=admin)[1]["user"] == {"username": "admin", "admin": True}
def post(note, who, ip, **extra):
    return request("POST", "/api/sightings", {"lat": 58, "lon": 8, "note": note, **extra}, {**who, "X-Forwarded-For": ip})[1]["id"]
held = post("Per Hansen truet meg", bob, "10.1.0.1", confirm_flagged=True)
reported = post("Roping og bråk", bob, "10.1.0.2")
calm = post("Mye folk", carol, "10.1.0.3")
request("POST", f"/api/sightings/{reported}/report", headers=carol)
overview = request("GET", "/api/admin/overview", headers=admin)[1]
assert [item["id"] for item in overview["pending"]] == [held] and overview["pending"][0]["flags"] == ["navn: Hansen"]
assert [(item["id"], item["reports_count"]) for item in overview["reported"]] == [(reported, 1)]
assert [item["id"] for item in overview["active"]] == [calm] and overview["active"][0]["owner_name"] == "carol"
assert "owner" not in overview["active"][0] and "password_hash" not in overview["users"][0]
# Only admins act, and only on known actions.
assert request("POST", f"/api/admin/sightings/{held}/approve", headers=bob)[0] == 403
assert request("POST", f"/api/admin/sightings/{held}/publish", headers=admin)[0] == 404
assert request("POST", "/api/admin/sightings/missing/delete", headers=admin)[0] == 404
assert request("POST", f"/api/admin/sightings/{held}/approve", headers={**admin, "Origin": "http://evil.example"})[0] == 403
assert request("POST", f"/api/admin/sightings/{held}/approve", headers=admin)[1] == {"ok": True}
assert request("POST", f"/api/admin/sightings/{reported}/approve", headers=admin)[1] == {"ok": True}
notes = sorted(item["note"] for item in request("GET", "/api/sightings", headers=carol)[1]["items"])
assert notes == ["Mye folk", "Per Hansen truet meg", "Roping og bråk"]  # Approval also clears carol's report.
assert request("POST", f"/api/admin/sightings/{calm}/delete", headers=admin)[1] == {"ok": True}
# A ban logs bob out, deletes his sightings and refuses his next login; admins cannot be banned.
assert request("POST", "/api/admin/users/admin/ban", headers=admin)[0] == 400
assert request("POST", "/api/admin/users/Bob/ban", headers=admin)[1] == {"ok": True}
assert request("GET", "/api/me", headers=bob)[1]["user"] is None
assert request("GET", "/api/sightings")[1]["items"] == []
status, payload, _ = request("POST", "/api/auth/login", {"username": "bob", "password": "secret1"})
assert status == 403 and "utestengt" in payload["error"]
request("POST", "/api/admin/users/bob/unban", headers=admin)
assert request("POST", "/api/auth/login", {"username": "bob", "password": "secret1"})[0] == 200
log = request("GET", "/api/admin/overview", headers=admin)[1]["log"]
assert [entry["action"] for entry in log] == ["unban", "ban", "delete", "approve", "approve"], log
assert log[2]["detail"].endswith(": Mye folk") and log[0]["admin"] == "admin"
# The log is kept for 30 days.
sql("UPDATE moderation_log SET at = at - 31 * 24 * 3600")
request("POST", "/api/admin/users/bob/ban", headers=admin)
assert [entry["action"] for entry in request("GET", "/api/admin/overview", headers=admin)[1]["log"]] == ["ban"]
""")

    def test_users_delete_their_account_with_its_sightings(self):
        run_in_copy(self, """
alice = session(request("POST", "/api/auth/register", {"username": "alice", "password": "secret1"})[2])
bob = session(request("POST", "/api/auth/register", {"username": "bob", "password": "secret1"}, {"X-Forwarded-For": "10.0.0.2"})[2])
mine = request("POST", "/api/sightings", {"lat": 58, "lon": 8}, alice)[1]["id"]
theirs = request("POST", "/api/sightings", {"lat": 58, "lon": 8}, {**bob, "X-Forwarded-For": "10.0.0.2"})[1]["id"]
request("POST", f"/api/sightings/{theirs}/like", headers=alice)
assert request("POST", "/api/auth/delete", {"password": "secret1"})[0] == 401
assert request("POST", "/api/auth/delete", {"password": "wrong"}, alice)[0] == 403
status, payload, cookies = request("POST", "/api/auth/delete", {"password": "secret1"}, alice)
assert status == 200 and "Max-Age=0" in cookies[0]
assert [item["id"] for item in request("GET", "/api/sightings")[1]["items"]] == [theirs]
assert sql("SELECT COUNT(*) FROM users WHERE key = 'alice'")[0][0] == 0
assert sql("SELECT COUNT(*) FROM likes")[0][0] == sql("SELECT COUNT(*) FROM sessions WHERE user_key = 'alice'")[0][0] == 0
assert request("GET", "/api/me", headers=bob)[1]["stats"]["xp"] == 10  # XP given stays.
assert request("POST", "/api/auth/login", {"username": "alice", "password": "secret1"})[0] == 401
""")

    def test_a_database_from_before_moderation_gets_the_new_columns(self):
        run_in_copy(self, """
import sqlite3
path = server.STORAGE_DIR / "old.db"
with sqlite3.connect(path) as db:
    db.executescript(\"\"\"
    CREATE TABLE users (key TEXT PRIMARY KEY, username TEXT NOT NULL, salt TEXT NOT NULL, password_hash TEXT NOT NULL,
        created_at REAL NOT NULL, xp INTEGER NOT NULL DEFAULT 0, likes_received INTEGER NOT NULL DEFAULT 0,
        sightings_count INTEGER NOT NULL DEFAULT 0);
    CREATE TABLE sightings (id TEXT PRIMARY KEY, lat REAL NOT NULL, lon REAL NOT NULL, route TEXT NOT NULL,
        note TEXT NOT NULL, reporter TEXT NOT NULL, owner TEXT, created_at REAL NOT NULL, stop_id TEXT NOT NULL,
        stop_name TEXT NOT NULL, distance_to_stop_m INTEGER);
    \"\"\")
    db.execute("INSERT INTO sightings VALUES ('old', 58, 8, '', 'Gammel', 'Anonym', NULL, ?, '', 'Sted', NULL)", (time.time(),))
db.close()
store = server.Store(path)
assert [item["note"] for item in store.list_sightings()] == ["Gammel"]
assert store.admin_overview()["active"][0]["flags"] == []
""")

    def test_legal_pages_are_public_and_the_admin_panel_is_hidden_from_non_admins(self):
        run_in_copy(self, """
def get(path, headers=None, method="GET"):
    connection = http.client.HTTPConnection("127.0.0.1", httpd.server_address[1])
    connection.request(method, path, headers=headers or {})
    response = connection.getresponse()
    return response.status, response.read().decode(), response.headers
for path, text in (("/personvern", "Personvernerklæring"), ("/vilkar", "Vilkår og regler")):
    status, body, _ = get(path)
    assert status == 200 and text in body and "bjorgojens@gmail.com" in body, path
user = session(request("POST", "/api/auth/register", {"username": "user", "password": "secret1"})[2])
admin = session(request("POST", "/api/auth/register", {"username": "boss", "password": "secret1"}, {"X-Forwarded-For": "10.0.0.2"})[2])
server.store.set_admin("boss", True)
missing = get("/missing")[1]
# Anonymous users, ordinary users and any spelling or folder trick get the same 404 as a missing page.
paths = ("/admin", "/admin.js", "/admin.html", "/ADMIN.html", "/Admin.js", "/admin/admin.html", "/../admin/admin.js",
         "/%61dmin", "/admin/", "//admin.js", "/./admin.js")
for headers in (None, user):
    for path in paths:
        for method in ("GET", "HEAD"):
            status, body, _ = get(path, headers, method)
            assert status == 404 and "moderering" not in body.lower() and (method == "HEAD" or body == missing), (path, headers, status)
# A banned admin loses access too; an admin gets the panel, kept out of caches and search engines.
for path, text in (("/admin", "BeeWare moderering"), ("/admin.js", "/api/admin/overview")):
    status, body, headers = get(path, admin)
    assert status == 200 and text in body, path
    assert headers["Cache-Control"] == "no-store" and headers["X-Robots-Tag"] == "noindex", path
    assert "frame-ancestors 'none'" in headers["Content-Security-Policy"], path
sql("UPDATE users SET banned_at = 1 WHERE key = 'boss'")
assert get("/admin", admin)[0] == 404
""")

    def test_nearest_stop_is_the_closest_one_and_names_match_ids(self):
        run_in_copy(self, """
data = server.transit_data
assert [stop["id"] for stop in data.find_nearby_stops(58.15, 8.0)] == ["east", "north"]
assert [stop["id"] for stop in data.find_nearby_stops(58.15, 8.0, limit=1)] == ["east"]
def report(**fields):
    item = request("POST", "/api/sightings", {"lat": 58.15, "lon": 8.0, **fields})[1]
    return item["stop_id"], item["stop_name"], item["distance_to_stop_m"]
# 588.854 m on the WGS84 ellipsoid (Vincenty); a sphere gives 587 m.
assert report() == ("east", "Ost", 589)
assert report(stop_name="Mitt sted") == ("", "Mitt sted", 589)
assert report(stop_name="Feil navn", stop_id="north") == ("north", "Nord", 589)
# Within centimetres of Vincenty's WGS84 distances: 1826.667 m at 71° N and 393.270 km from Oslo to Trondheim.
assert abs(server.distance_km(71.1, 25.76, 71.11, 25.8) - 1.826667) < 0.00005
assert abs(server.distance_km(59.911, 10.75, 63.4361, 10.4011) - 393.270) < 0.005
assert abs(server.distance_km(58.059, 8, -58.059, -172) - 20003.931) < 0.001  # Opposite points: half a meridian.
""", data={"stops.txt": "stop_id,stop_name,stop_lat,stop_lon\nnorth,Nord,58.165,8.0\neast,Ost,58.15,8.01\nfar,Fjern,59.0,8.0\n"})

    def test_every_response_refuses_framing_and_sniffing(self):
        run_in_copy(self, """
for path, status in (("/", 200), ("/app.js", 200), ("/basemap.js", 200), ("/map-style.json", 200),
                     ("/vendor/maplibre-gl-csp-worker.js", 200), ("/api/config", 200), ("/missing.js", 404)):
    connection = http.client.HTTPConnection("127.0.0.1", httpd.server_address[1])
    connection.request("GET", path)
    response = connection.getresponse()
    assert response.status == status, (path, response.status)
    assert "frame-ancestors 'none'" in response.headers["Content-Security-Policy"], path
    assert response.headers["X-Frame-Options"] == "DENY", path
    assert "connect-src 'self' https://tiles.openfreemap.org" in response.headers["Content-Security-Policy"], path
    assert "worker-src 'self'" in response.headers["Content-Security-Policy"], path
    assert response.headers["X-Content-Type-Options"] == "nosniff", path
    # Static files are checked for a newer version, so an update reaches every browser at once.
    assert response.headers["Cache-Control"] == ("no-store" if path.startswith("/api/") else "no-cache"), path
connection = http.client.HTTPConnection("127.0.0.1", httpd.server_address[1])
connection.request("GET", "/vendor/leaflet.js", headers={"If-Modified-Since": "Fri, 01 Jan 2100 00:00:00 GMT"})
assert connection.getresponse().status == 304  # Unchanged: no new download.
""")

    def test_every_failure_still_gets_an_http_answer(self):
        run_in_copy(self, """
import socket
def raw(data):
    client = socket.create_connection(("127.0.0.1", httpd.server_address[1]))
    client.sendall(data)
    return client.recv(64)
assert raw(b"GET http://[ HTTP/1.0\\r\\n\\r\\n").startswith(b"HTTP/1.0 400")
assert raw(b"GET /%00 HTTP/1.0\\r\\n\\r\\n").startswith(b"HTTP/1.0 404")
assert raw(b"HEAD /%00 HTTP/1.0\\r\\n\\r\\n").startswith(b"HTTP/1.0 404")
assert raw(b"HEAD / HTTP/1.0\\r\\n\\r\\n").startswith(b"HTTP/1.0 200")
def locked(*args):
    raise server.sqlite3.OperationalError("database is locked")
server.store.add_sighting = locked
assert request("POST", "/api/sightings", {"lat": 58, "lon": 8})[0] == 503
server.store.list_sightings = lambda *args: 1 / 0
assert request("GET", "/api/sightings")[0] == 500

# A worker thread that cannot start gives its connection slot back.
httpd.connection_slots = threading.BoundedSemaphore(1)
start = threading.Thread.start
threading.Thread.start = lambda self: 1 / 0
assert request("GET", "/api/config")[0] == 503
threading.Thread.start = start
assert request("GET", "/api/config")[0] == 200
assert request("HEAD", "/api/config")[:2] == (200, None)

# A full server says so instead of hanging up.
httpd.connection_slots = threading.BoundedSemaphore(1)
httpd.connection_slots.acquire()
assert request("GET", "/api/config")[0] == 503

# A body that never arrives gets 408 once the socket timeout runs out.
httpd.connection_slots.release()
server.AppHandler.timeout = 0.2
body_missing = b"POST /api/auth/login HTTP/1.0\\r\\nContent-Type: application/json\\r\\nContent-Length: 10\\r\\n\\r\\n"
assert raw(body_missing).startswith(b"HTTP/1.0 408")
""")
