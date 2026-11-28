"""Idempotent seed script inserting 20 fake hospitals across Delhi-NCR."""

import asyncio
from dataclasses import dataclass

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import get_settings
from app.core.database import get_session_factory
from app.core.logging import configure_logging, get_logger
from app.models.hospital import Hospital

logger = get_logger(__name__)


@dataclass(frozen=True)
class SeedHospitalSpec:
    """Seed specification for a Delhi-NCR hospital node."""

    name: str
    registration_no: str
    latitude: float
    longitude: float
    address: str
    verified: bool
    contact: str


DELHI_NCR_HOSPITALS: tuple[SeedHospitalSpec, ...] = (
    SeedHospitalSpec(
        name="AIIMS Delhi Trauma & Oncology Wing (Demo)",
        registration_no="DL-NCR-HFR-001",
        latitude=28.5672,
        longitude=77.2100,
        address="Ansari Nagar East, New Delhi, Delhi 110029",
        verified=True,
        contact="+91-11-26588500",
    ),
    SeedHospitalSpec(
        name="Safdarjung Regional Medical Centre (Demo)",
        registration_no="DL-NCR-HFR-002",
        latitude=28.5681,
        longitude=77.2058,
        address="Ring Road, Ansari Nagar West, New Delhi, Delhi 110029",
        verified=True,
        contact="+91-11-26707444",
    ),
    SeedHospitalSpec(
        name="Sir Ganga Ram City Hospital (Demo)",
        registration_no="DL-NCR-HFR-003",
        latitude=28.6388,
        longitude=77.1897,
        address="Rajinder Nagar, New Delhi, Delhi 110060",
        verified=True,
        contact="+91-11-25750000",
    ),
    SeedHospitalSpec(
        name="Lok Nayak Jai Prakash Hospital (Demo)",
        registration_no="DL-NCR-HFR-004",
        latitude=28.6384,
        longitude=77.2386,
        address="Jawaharlal Nehru Marg, Delhi Gate, New Delhi, Delhi 110002",
        verified=True,
        contact="+91-11-23236000",
    ),
    SeedHospitalSpec(
        name="Ram Manohar Lohia Care Institute (Demo)",
        registration_no="DL-NCR-HFR-005",
        latitude=28.6256,
        longitude=77.2022,
        address="Baba Kharak Singh Marg, Connaught Place, New Delhi 110001",
        verified=True,
        contact="+91-11-23404286",
    ),
    SeedHospitalSpec(
        name="Indraprastha Apollo Sarita Vihar (Demo)",
        registration_no="DL-NCR-HFR-006",
        latitude=28.5416,
        longitude=77.2833,
        address="Mathura Road, Sarita Vihar, New Delhi, Delhi 110076",
        verified=True,
        contact="+91-11-71791090",
    ),
    SeedHospitalSpec(
        name="Max Super Speciality Saket (Demo)",
        registration_no="DL-NCR-HFR-007",
        latitude=28.5276,
        longitude=77.2119,
        address="Press Enclave Marg, Saket, New Delhi, Delhi 110017",
        verified=True,
        contact="+91-11-26515050",
    ),
    SeedHospitalSpec(
        name="Fortis Flt Lt Rajan Dhall Vasant Kunj (Demo)",
        registration_no="DL-NCR-HFR-008",
        latitude=28.5227,
        longitude=77.1526,
        address="Sector B Pocket 1, Aruna Asaf Ali Marg, Vasant Kunj, Delhi 110070",
        verified=True,
        contact="+91-11-42776222",
    ),
    SeedHospitalSpec(
        name="Manipal Dwarka Multispeciality (Demo)",
        registration_no="DL-NCR-HFR-009",
        latitude=28.5919,
        longitude=77.0717,
        address="Sector 6, Dwarka, New Delhi, Delhi 110075",
        verified=True,
        contact="+91-11-49674967",
    ),
    SeedHospitalSpec(
        name="BLK-Max Pusa Road Medical Centre (Demo)",
        registration_no="DL-NCR-HFR-010",
        latitude=28.6435,
        longitude=77.1795,
        address="Pusa Road, Radha Soami Satsang, Rajendra Place, Delhi 110005",
        verified=True,
        contact="+91-11-30403040",
    ),
    SeedHospitalSpec(
        name="Max Shalimar Bagh Cancer Care (Demo)",
        registration_no="DL-NCR-HFR-011",
        latitude=28.7279,
        longitude=77.1528,
        address="FC-50, C and D Block, Shalimar Bagh, Delhi 110088",
        verified=True,
        contact="+91-11-66422222",
    ),
    SeedHospitalSpec(
        name="Guru Teg Bahadur Dilshad Garden (Demo)",
        registration_no="DL-NCR-HFR-012",
        latitude=28.6836,
        longitude=77.3095,
        address="Tahirpur Road, Dilshad Garden, Delhi 110095",
        verified=True,
        contact="+91-11-22586262",
    ),
    SeedHospitalSpec(
        name="Max Patparganj East Delhi (Demo)",
        registration_no="DL-NCR-HFR-013",
        latitude=28.6334,
        longitude=77.3091,
        address="108A Indraprastha Extension, Patparganj, Delhi 110092",
        verified=True,
        contact="+91-11-43033333",
    ),
    SeedHospitalSpec(
        name="Medanta The Medicity Gurugram (Demo)",
        registration_no="DL-NCR-HFR-014",
        latitude=28.4395,
        longitude=77.0406,
        address="CH Baktawar Singh Road, Sector 38, Gurugram, Haryana 122001",
        verified=True,
        contact="+91-124-4141414",
    ),
    SeedHospitalSpec(
        name="Artemis Health Institute Gurugram (Demo)",
        registration_no="DL-NCR-HFR-015",
        latitude=28.4316,
        longitude=77.0725,
        address="Sector 51, Gurugram, Haryana 122001",
        verified=True,
        contact="+91-124-4511111",
    ),
    SeedHospitalSpec(
        name="Fortis Memorial Research Gurugram (Demo)",
        registration_no="DL-NCR-HFR-016",
        latitude=28.4566,
        longitude=77.0734,
        address="Sector 44, Opposite HUDA City Centre, Gurugram, Haryana 122002",
        verified=True,
        contact="+91-124-4962200",
    ),
    SeedHospitalSpec(
        name="Fortis Hospital Sector 62 Noida (Demo)",
        registration_no="DL-NCR-HFR-017",
        latitude=28.6184,
        longitude=77.3726,
        address="B-22, Sector 62, Noida, Uttar Pradesh 201301",
        verified=True,
        contact="+91-120-2400222",
    ),
    SeedHospitalSpec(
        name="Jaypee Hospital Sector 128 Noida (Demo)",
        registration_no="DL-NCR-HFR-018",
        latitude=28.5159,
        longitude=77.3712,
        address="Sector 128, Wish Town, Noida, Uttar Pradesh 201304",
        verified=True,
        contact="+91-120-4122222",
    ),
    SeedHospitalSpec(
        name="Yashoda Super Speciality Kaushambi (Demo)",
        registration_no="DL-NCR-HFR-019",
        latitude=28.6448,
        longitude=77.3237,
        address="H-1, Kaushambi, Ghaziabad, Uttar Pradesh 201010",
        verified=True,
        contact="+91-120-4189500",
    ),
    SeedHospitalSpec(
        name="Amrita Hospital Sector 88 Faridabad (Demo)",
        registration_no="DL-NCR-HFR-020",
        latitude=28.4265,
        longitude=77.3506,
        address="Mata Amritanandamayi Marg, Sector 88, Faridabad, Haryana 121002",
        verified=True,
        contact="+91-129-2851234",
    ),
)


async def seed_hospitals(session: AsyncSession) -> int:
    """Insert missing Delhi-NCR hospitals idempotently and return inserted count."""
    existing_regs = set(
        (await session.scalars(select(Hospital.registration_no))).all()
    )

    inserted = 0
    for spec in DELHI_NCR_HOSPITALS:
        if spec.registration_no in existing_regs:
            continue
        hospital = Hospital(
            name=spec.name,
            registration_no=spec.registration_no,
            location=f"SRID=4326;POINT({spec.longitude} {spec.latitude})",
            address=spec.address,
            verified=spec.verified,
            contact=spec.contact,
        )
        session.add(hospital)
        inserted += 1

    await session.commit()
    logger.info(
        "seed_hospitals_completed",
        inserted=inserted,
        total_configured=len(DELHI_NCR_HOSPITALS),
    )
    return inserted


async def _run_cli() -> None:
    """Run hospital seeding against configured database."""
    settings = get_settings()
    configure_logging(log_level=settings.LOG_LEVEL, json_logs=settings.LOG_JSON)
    session_factory = get_session_factory(settings)
    async with session_factory() as session:
        await seed_hospitals(session)


if __name__ == "__main__":
    asyncio.run(_run_cli())
