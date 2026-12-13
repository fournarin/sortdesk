"""Reference data for the fictional sort center: destination hubs, chutes,
outbound routes, stations and staff.

Province names are real; everything else (volumes, routes, times) is made up.
"""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np

# code, Thai name, English name, region, volume weight
HUBS: list[tuple[str, str, str, str, float]] = [
    ("BKK-N", "กรุงเทพฯ เหนือ", "Bangkok North", "BKK", 4.0),
    ("BKK-E", "กรุงเทพฯ ตะวันออก", "Bangkok East", "BKK", 4.0),
    ("BKK-S", "กรุงเทพฯ ใต้", "Bangkok South", "BKK", 4.0),
    ("BKK-W", "กรุงเทพฯ ตะวันตก", "Bangkok West", "BKK", 3.5),
    ("BKK-C", "กรุงเทพฯ กลาง", "Bangkok Central", "BKK", 3.5),
    ("BKK-T", "กรุงเทพฯ ฝั่งธน", "Bangkok Thonburi", "BKK", 3.5),
    ("NBI", "นนทบุรี", "Nonthaburi", "METRO", 2.8),
    ("PTE", "ปทุมธานี", "Pathum Thani", "METRO", 2.6),
    ("SPK", "สมุทรปราการ", "Samut Prakan", "METRO", 2.8),
    ("SKN", "สมุทรสาคร", "Samut Sakhon", "METRO", 1.6),
    ("NPT", "นครปฐม", "Nakhon Pathom", "METRO", 1.6),
    ("AYA", "พระนครศรีอยุธยา", "Ayutthaya", "CENTRAL", 1.0),
    ("ATG", "อ่างทอง", "Ang Thong", "CENTRAL", 0.4),
    ("LRI", "ลพบุรี", "Lopburi", "CENTRAL", 0.8),
    ("SRI", "สระบุรี", "Saraburi", "CENTRAL", 0.8),
    ("SBR", "สิงห์บุรี", "Sing Buri", "CENTRAL", 0.4),
    ("CNT", "ชัยนาท", "Chai Nat", "CENTRAL", 0.4),
    ("SPB", "สุพรรณบุรี", "Suphan Buri", "CENTRAL", 0.8),
    ("KRI", "กาญจนบุรี", "Kanchanaburi", "CENTRAL", 0.8),
    ("RBR", "ราชบุรี", "Ratchaburi", "CENTRAL", 0.8),
    ("PBI", "เพชรบุรี", "Phetchaburi", "CENTRAL", 0.6),
    ("PKN", "ประจวบคีรีขันธ์", "Prachuap Khiri Khan", "CENTRAL", 0.6),
    ("NYK", "นครนายก", "Nakhon Nayok", "CENTRAL", 0.4),
    ("CBI", "ชลบุรี", "Chonburi", "EAST", 3.0),
    ("RYG", "ระยอง", "Rayong", "EAST", 1.6),
    ("CTI", "จันทบุรี", "Chanthaburi", "EAST", 0.8),
    ("TRT", "ตราด", "Trat", "EAST", 0.4),
    ("CCO", "ฉะเชิงเทรา", "Chachoengsao", "EAST", 1.0),
    ("PRI", "ปราจีนบุรี", "Prachinburi", "EAST", 0.6),
    ("SKW", "สระแก้ว", "Sa Kaeo", "EAST", 0.5),
    ("CMI", "เชียงใหม่", "Chiang Mai", "NORTH", 2.5),
    ("CRI", "เชียงราย", "Chiang Rai", "NORTH", 1.2),
    ("LPG", "ลำปาง", "Lampang", "NORTH", 0.7),
    ("LPN", "ลำพูน", "Lamphun", "NORTH", 0.5),
    ("PLK", "พิษณุโลก", "Phitsanulok", "NORTH", 1.0),
    ("NSN", "นครสวรรค์", "Nakhon Sawan", "NORTH", 1.0),
    ("PNB", "เพชรบูรณ์", "Phetchabun", "NORTH", 0.7),
    ("STI", "สุโขทัย", "Sukhothai", "NORTH", 0.5),
    ("UTD", "อุตรดิตถ์", "Uttaradit", "NORTH", 0.4),
    ("KPT", "กำแพงเพชร", "Kamphaeng Phet", "NORTH", 0.5),
    ("KKN", "ขอนแก่น", "Khon Kaen", "NORTHEAST", 2.0),
    ("NMA", "นครราชสีมา", "Nakhon Ratchasima", "NORTHEAST", 2.5),
    ("UDN", "อุดรธานี", "Udon Thani", "NORTHEAST", 1.6),
    ("UBN", "อุบลราชธานี", "Ubon Ratchathani", "NORTHEAST", 1.5),
    ("BRM", "บุรีรัมย์", "Buriram", "NORTHEAST", 1.0),
    ("SRN", "สุรินทร์", "Surin", "NORTHEAST", 0.9),
    ("SSK", "ศรีสะเกษ", "Sisaket", "NORTHEAST", 0.9),
    ("RET", "ร้อยเอ็ด", "Roi Et", "NORTHEAST", 0.8),
    ("MKM", "มหาสารคาม", "Maha Sarakham", "NORTHEAST", 0.7),
    ("SNK", "สกลนคร", "Sakon Nakhon", "NORTHEAST", 0.7),
    ("NKI", "หนองคาย", "Nong Khai", "NORTHEAST", 0.5),
    ("CPM", "ชัยภูมิ", "Chaiyaphum", "NORTHEAST", 0.7),
    ("SNI", "สุราษฎร์ธานี", "Surat Thani", "SOUTH", 1.2),
    ("NRT", "นครศรีธรรมราช", "Nakhon Si Thammarat", "SOUTH", 1.2),
    ("SKA", "สงขลา", "Songkhla", "SOUTH", 1.8),
    ("PKT", "ภูเก็ต", "Phuket", "SOUTH", 1.2),
    ("KBI", "กระบี่", "Krabi", "SOUTH", 0.6),
    ("TRG", "ตรัง", "Trang", "SOUTH", 0.6),
    ("CPN", "ชุมพร", "Chumphon", "SOUTH", 0.5),
    ("PTN", "ปัตตานี", "Pattani", "SOUTH", 0.5),
]

# Long-haul regions leave first so trucks reach far hubs by morning.
# (minutes after midnight of the departure day, may exceed 1440 = next day)
REGION_DEPART = {
    "SOUTH": 20 * 60 + 30,
    "NORTH": 21 * 60 + 30,
    "NORTHEAST": 22 * 60,
    "EAST": 24 * 60 + 30,
    "CENTRAL": 25 * 60 + 30,
    "METRO": 27 * 60,
    "BKK": 28 * 60,
}
SECOND_TRIP_REGIONS = {"BKK": 13 * 60, "METRO": 14 * 60}
CUTOFF_BEFORE_DEPART_MIN = 40

ROLES = ("unload", "induct", "manual_sort", "load")
SHIFTS = ("day", "evening", "night")  # 07-15, 15-23, 23-07
SHIFT_START_MIN = {"day": 7 * 60, "evening": 15 * 60, "night": 23 * 60}
POOL_PER_SHIFT = {"unload": 24, "induct": 9, "manual_sort": 7, "load": 15}

N_DOCKS = 8
N_INDUCT = 6
N_MANUAL = 6


@dataclass
class Reference:
    hubs: list[dict]
    chutes: list[dict]
    routes: list[dict]
    stations: list[dict]
    staff: list[dict]
    hub_weight: np.ndarray  # normalised, aligned with hubs
    hub_chutes: dict[int, list[int]]  # hub index -> chute ids
    hub_route: dict[int, list[int]]  # hub index -> route ids


def build_reference(rng: np.random.Generator) -> Reference:
    hubs = []
    for i, (code, th, en, region, w) in enumerate(HUBS):
        hubs.append(dict(hub_id=i + 1, code=code, name_th=th, name_en=en, region=region, weight=w))
    weights = np.array([h["weight"] for h in hubs], dtype=float)
    weights /= weights.sum()

    # 90 chutes: busiest hubs get more than one
    chutes, hub_chutes = [], {}
    order = np.argsort(-weights)
    n_chutes = {i: 1 for i in range(len(hubs))}
    extra = 90 - len(hubs)
    for i in order:
        if extra == 0:
            break
        add = 2 if weights[i] > 0.04 else 1
        add = min(add, extra)
        n_chutes[i] += add
        extra -= add
    cid = 1
    for i, h in enumerate(hubs):
        hub_chutes[i] = []
        for _ in range(n_chutes[i]):
            chutes.append(dict(chute_id=cid, hub_id=h["hub_id"], capacity_parcels=400))
            hub_chutes[i].append(cid)
            cid += 1

    # one route per hub, plus a midday second trip for Bangkok and metro
    routes, hub_route = [], {}
    rid = 1
    for i, h in enumerate(hubs):
        hub_route[i] = []
        stagger = int(rng.integers(0, 6)) * 5
        times = [REGION_DEPART[h["region"]] + stagger]
        if h["region"] in SECOND_TRIP_REGIONS:
            times.append(SECOND_TRIP_REGIONS[h["region"]] + stagger)
        for dep in times:
            routes.append(
                dict(
                    route_id=rid,
                    hub_id=h["hub_id"],
                    depart_min=dep,
                    cutoff_min=dep - CUTOFF_BEFORE_DEPART_MIN,
                    # sized for an ordinary day, so peak days overflow
                    capacity=int(max(1500, round(100_000 * weights[i] / len(times) * 1.6, -2))),
                )
            )
            hub_route[i].append(rid)
            rid += 1

    stations = []
    sid = 1
    for kind, n, rate in (("dock", N_DOCKS, 1500), ("induct", N_INDUCT, 1700), ("manual_sort", N_MANUAL, 500)):
        for k in range(n):
            stations.append(dict(station_id=sid, station_type=kind, code=f"{kind.upper()}-{k + 1:02d}", rated_pph=rate))
            sid += 1

    staff = []
    st = 1
    for shift in SHIFTS:
        for role in ROLES:
            for _ in range(POOL_PER_SHIFT[role]):
                staff.append(
                    dict(
                        staff_id=st,
                        role=role,
                        home_shift=shift,
                        skill_level=int(rng.choice([1, 2, 3], p=[0.3, 0.5, 0.2])),
                    )
                )
                st += 1

    return Reference(hubs, chutes, routes, stations, staff, weights, hub_chutes, hub_route)
