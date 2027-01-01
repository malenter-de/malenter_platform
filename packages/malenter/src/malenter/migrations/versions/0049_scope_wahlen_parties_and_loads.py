"""Scope local ``wahlen.party`` rows per municipality and enforce load/municipality FKs.

Revision ID: 0049
Revises: 0048
Create Date: 2026-12-31

The upgrade deletes local parties no option uses, directly or as a predecessor:
at 0048 nothing says whose they are, and a load writes them again from
``parties.toml``.

The downgrade drops title, address, publisher and retrieval date of a load.
``core.document`` keeps the values of the first load; where a municipality
declared others since, load the file again after the downgrade.

Two links stay open, because no composite key reaches them: the municipality
of ``unit.area_id`` and ``place.area_id`` lives in ``core.area_relation``.
The loader derives both from the municipality it loads.
"""

from __future__ import annotations

from collections.abc import Sequence

from alembic import op

revision: str = "0049"
down_revision: str | Sequence[str] | None = "0048"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

# Frozen nationwide party keys shipped in packages/wahlen/src/wahlen/data/national_parties.toml
# at revision 0049 so in-place upgrades tell nationwide identities from local ones without
# importing wahlen from malenter.
_NATIONAL_KEYS_TEXT = (
    "5-prozent-block 50plus ab-2000 abg ad-demokraten adm afd agfg apd appd "
    "arbeitnehmer-europa asd asp aud auf aufbruch autonome avp b90-gr bdd bergpartei "
    "bewusstsein bfb bgd bge big bp bsw buendnis-c buendnis-deutschland buendnis21 "
    "buergerbewegung buergerpartei bueso bwk cbv cdu cdu-csu chance-2000 cm csu dava ddd "
    "demokraten deutsche-union dfp dgl dib die-direkte die-einheit die-frauen die-grauen "
    "die-grauen-generationspartei die-linke die-partei die-rechte die-violetten diebasis "
    "diem25 dkp dlvh dm dmp dp dpd dritter-weg drp dsp dsu du du-uap dvp dvu eap ede efp "
    "familie fap fbi fbu fdp forum fp-deutschland frauenpartei freie-union freie-waehler "
    "frieden fsu fuer-volksentscheide fwd gartenpartei gb-bhe gim graue graue-panther grl "
    "gruene heimat hp humanwirtschaftspartei ipd kbw klimaliste klimaliste-bw kpd kpd-1918 "
    "ld letzte-generation lfk liebe liga lkr llsh menschliche-welt mera25 mg mieterpartei "
    "mlpd mud muendige-buerger naturgesetz nein neue-liberale newropeans nichtwaehler oedp "
    "oeko-union oekolinx offensive-d partei-fuer-die-tiere pass patrioten pbc pdf pdh pdv "
    "pead piraten prg pro-deutschland pro-dm pro-nrw rentner rep rfp rrp s-h-p sgp shb "
    "shlp spad spd ssw statt-partei team-todenhoefer thp tierschutz-hier tierschutzallianz "
    "tierschutzpartei uap unabhaengige unabhaengige-kandidaten ust uwsh v v-partei3 vaa "
    "verbraucherschutzpartei verjuengungsforschung vl volksabstimmung volt werteunion wsh "
    "zentrum zukunft-sh"
)
_NATIONAL_PARTY_KEYS: tuple[str, ...] = tuple(_NATIONAL_KEYS_TEXT.split())
_NATIONAL_KEYS_ARRAY_SQL = (
    "ARRAY[" + ", ".join(f"'{k}'" for k in _NATIONAL_PARTY_KEYS) + "]::text[]"
)

_PREFLIGHT_INTEGRITY_DO = """
DO $$
DECLARE
    bad text;
BEGIN
    SELECT string_agg(
        format('(election_id=%s, slug=%L, area_id=%s, runs_after_id=%s, prev_area_id=%s)',
               e.id, e.slug, e.area_id, e.runs_after_id, prev.area_id),
        ', ' ORDER BY e.id
    ) INTO bad
    FROM wahlen.election e
    JOIN wahlen.election prev ON prev.id = e.runs_after_id
    WHERE prev.area_id <> e.area_id;
    IF bad IS NOT NULL THEN
        RAISE EXCEPTION 'Cannot upgrade migration 0049: wahlen.election runs_after_id crosses municipalities: %.', bad;
    END IF;

    SELECT string_agg(
        format('(unit_id=%s, unit_load_id=%s, contest_id=%s, contest_load_id=%s)',
               t.unit_id, u.load_id, t.contest_id, c.load_id),
        ', ' ORDER BY t.unit_id, t.contest_id
    ) INTO bad
    FROM wahlen.turnout t
    JOIN wahlen.unit u ON u.id = t.unit_id
    JOIN wahlen.contest c ON c.id = t.contest_id
    WHERE u.load_id <> c.load_id;
    IF bad IS NOT NULL THEN
        RAISE EXCEPTION 'Cannot upgrade migration 0049: wahlen.turnout joins unit and contest of different loads: %.', bad;
    END IF;

    SELECT string_agg(
        format('(unit_id=%s, unit_load_id=%s, option_id=%s, option_load_id=%s)',
               v.unit_id, u.load_id, v.option_id, c.load_id),
        ', ' ORDER BY v.unit_id, v.option_id
    ) INTO bad
    FROM wahlen.vote v
    JOIN wahlen.unit u ON u.id = v.unit_id
    JOIN wahlen.option o ON o.id = v.option_id
    JOIN wahlen.contest c ON c.id = o.contest_id
    WHERE u.load_id <> c.load_id;
    IF bad IS NOT NULL THEN
        RAISE EXCEPTION 'Cannot upgrade migration 0049: wahlen.vote joins unit and option of different loads: %.', bad;
    END IF;

    SELECT string_agg(format('(unit_id=%s, option_id=%s)', unit_id, option_id), ', ' ORDER BY unit_id, option_id)
    INTO bad
    FROM wahlen.vote
    WHERE votes IS NULL AND printed_share IS NULL;
    IF bad IS NOT NULL THEN
        RAISE EXCEPTION 'Cannot upgrade migration 0049: wahlen.vote rows have neither votes nor printed_share: %.', bad;
    END IF;

    SELECT string_agg(
        format('(load_id=%s, option_id=%s, option_load_id=%s, unit_id=%s, unit_load_id=%s)',
               s.load_id, s.option_id, c.load_id, COALESCE(s.unit_id::text, 'NULL'), COALESCE(u.load_id::text, 'NULL')),
        ', ' ORDER BY s.load_id, s.option_id
    ) INTO bad
    FROM wahlen.seat s
    JOIN wahlen.option o ON o.id = s.option_id
    JOIN wahlen.contest c ON c.id = o.contest_id
    LEFT JOIN wahlen.unit u ON u.id = s.unit_id
    WHERE s.load_id <> c.load_id OR (s.unit_id IS NOT NULL AND s.load_id <> u.load_id);
    IF bad IS NOT NULL THEN
        RAISE EXCEPTION 'Cannot upgrade migration 0049: wahlen.seat joins option or unit of another load: %.', bad;
    END IF;

    SELECT string_agg(
        format('(place_id=%s, place_municipality_id=%s, unit_id=%s, unit_municipality_id=%s)',
               pu.place_id, p.municipality_id, pu.unit_id, e.area_id),
        ', ' ORDER BY pu.place_id, pu.unit_id
    ) INTO bad
    FROM wahlen.place_unit pu
    JOIN wahlen.place p ON p.id = pu.place_id
    JOIN wahlen.unit u ON u.id = pu.unit_id
    JOIN wahlen.load l ON l.id = u.load_id
    JOIN wahlen.election e ON e.id = l.election_id
    WHERE p.municipality_id <> e.area_id;
    IF bad IS NOT NULL THEN
        RAISE EXCEPTION 'Cannot upgrade migration 0049: wahlen.place_unit holds a unit of another municipality: %.', bad;
    END IF;

    SELECT string_agg(
        format('(reference_load_id=%s, contest_kind=%L, contest_position=%s, basis=%L, option_position=%s)',
               rv.reference_load_id, rv.contest_kind, rv.contest_position, rv.basis, rv.option_position),
        ', ' ORDER BY rv.reference_load_id, rv.contest_kind, rv.contest_position, rv.basis, rv.option_position
    ) INTO bad
    FROM wahlen.reference_vote rv
    LEFT JOIN wahlen.reference_turnout rt
      ON rt.reference_load_id = rv.reference_load_id
     AND rt.contest_kind = rv.contest_kind
     AND rt.contest_position = rv.contest_position
     AND rt.basis = rv.basis
    WHERE rt.reference_load_id IS NULL;
    IF bad IS NOT NULL THEN
        RAISE EXCEPTION 'Cannot upgrade migration 0049: wahlen.reference_vote rows lack a matching wahlen.reference_turnout row: %.', bad;
    END IF;
END
$$
"""

_PREFLIGHT_PARTY_DO = """
DO $$
DECLARE
    bad text;
BEGIN
    SELECT string_agg(format('(key=%L, successor_of=%L)', p.key, p.successor_of), ', ' ORDER BY p.key)
    INTO bad
    FROM wahlen.party p
    JOIN wahlen.party pred ON pred.key = p.successor_of
    WHERE p.is_local IS FALSE AND pred.is_local IS NULL;
    IF bad IS NOT NULL THEN
        RAISE EXCEPTION 'Cannot upgrade migration 0049: nationwide wahlen.party rows continue a local party: %.', bad;
    END IF;
END
$$
"""

_DOWNGRADE_PARTY_CHECK_DO = """
DO $$
DECLARE
    dup text;
BEGIN
    SELECT string_agg(
        format('(key=%L, owners=[%s], names=[%s])', key, owners, names),
        ', ' ORDER BY key
    ) INTO dup
    FROM (
        SELECT
            key,
            string_agg(COALESCE(owner_area_id::text, 'national'), ',' ORDER BY owner_area_id NULLS FIRST) AS owners,
            string_agg(name, ' / ' ORDER BY owner_area_id NULLS FIRST) AS names
        FROM wahlen.party
        GROUP BY key
        HAVING count(*) > 1
    ) AS d;
    IF dup IS NOT NULL THEN
        RAISE EXCEPTION 'Cannot downgrade migration 0049: multiple wahlen.party rows share one key: %.', dup;
    END IF;
END
$$
"""

_PUB_CONSTRAINTS_BLOCK = """
wahlen_election :: ck_pub_wahlen_election_runs_after_not_self :: CHECK (runs_after_slug IS NULL OR runs_after_slug <> slug)
wahlen_election :: fk_pub_wahlen_election_runs_after :: FOREIGN KEY (release_id, ars, runs_after_slug) REFERENCES published.wahlen_election (release_id, ars, slug) DEFERRABLE INITIALLY DEFERRED
wahlen_option :: fk_pub_wahlen_option_election :: FOREIGN KEY (release_id, ars, election_slug) REFERENCES published.wahlen_election (release_id, ars, slug)
wahlen_election_note :: fk_pub_wahlen_enote_election :: FOREIGN KEY (release_id, ars, election_slug) REFERENCES published.wahlen_election (release_id, ars, slug)
wahlen_unit :: fk_pub_wahlen_unit_election :: FOREIGN KEY (release_id, ars, election_slug) REFERENCES published.wahlen_election (release_id, ars, slug) DEFERRABLE INITIALLY DEFERRED
wahlen_unit :: fk_pub_wahlen_unit_place :: FOREIGN KEY (release_id, ars, place_slug) REFERENCES published.wahlen_place (release_id, ars, place_slug) DEFERRABLE INITIALLY DEFERRED
wahlen_turnout :: fk_pub_wahlen_turnout_unit :: FOREIGN KEY (release_id, ars, election_slug, unit_key) REFERENCES published.wahlen_unit (release_id, ars, election_slug, unit_key)
wahlen_vote :: fk_pub_wahlen_vote_unit :: FOREIGN KEY (release_id, ars, election_slug, unit_key) REFERENCES published.wahlen_unit (release_id, ars, election_slug, unit_key)
wahlen_vote :: fk_pub_wahlen_vote_option :: FOREIGN KEY (release_id, ars, election_slug, contest_kind, contest_position, option_position) REFERENCES published.wahlen_option (release_id, ars, election_slug, contest_kind, contest_position, option_position)
wahlen_vote :: ck_pub_wahlen_vote_has_value :: CHECK (votes IS NOT NULL OR printed_share IS NOT NULL)
wahlen_seat :: fk_pub_wahlen_seat_option :: FOREIGN KEY (release_id, ars, election_slug, contest_kind, contest_position, option_position) REFERENCES published.wahlen_option (release_id, ars, election_slug, contest_kind, contest_position, option_position)
wahlen_seat :: fk_pub_wahlen_seat_unit :: FOREIGN KEY (release_id, ars, election_slug, unit_key) REFERENCES published.wahlen_unit (release_id, ars, election_slug, unit_key)
wahlen_source :: fk_pub_wahlen_source_election :: FOREIGN KEY (release_id, ars, election_slug) REFERENCES published.wahlen_election (release_id, ars, slug) DEFERRABLE INITIALLY DEFERRED
wahlen_check :: fk_pub_wahlen_check_source :: FOREIGN KEY (release_id, ars, election_slug, source_id) REFERENCES published.wahlen_source (release_id, ars, election_slug, source_id)
wahlen_reference :: fk_pub_wahlen_ref_turnout :: FOREIGN KEY (release_id, area_key, election_slug, contest_kind, contest_position, basis) REFERENCES published.wahlen_reference_turnout (release_id, area_key, election_slug, contest_kind, contest_position, basis)
wahlen_direct_vote_option :: fk_pub_wahlen_dv_opt_vote :: FOREIGN KEY (release_id, ars, direct_vote_position) REFERENCES published.wahlen_direct_vote (release_id, ars, position)
wahlen_direct_vote_result :: fk_pub_wahlen_dv_res_vote :: FOREIGN KEY (release_id, ars, direct_vote_position) REFERENCES published.wahlen_direct_vote (release_id, ars, position)
wahlen_direct_vote_count :: fk_pub_wahlen_dv_cnt_res :: FOREIGN KEY (release_id, ars, direct_vote_position, result_position) REFERENCES published.wahlen_direct_vote_result (release_id, ars, direct_vote_position, result_position)
wahlen_direct_vote_count :: fk_pub_wahlen_dv_cnt_opt :: FOREIGN KEY (release_id, ars, direct_vote_position, option_position) REFERENCES published.wahlen_direct_vote_option (release_id, ars, direct_vote_position, option_position)
"""

_PUBLISHED_CONSTRAINTS: tuple[tuple[str, str, str], ...] = tuple(
    (f"published.{tbl}", name, defn)
    for line in _PUB_CONSTRAINTS_BLOCK.strip().splitlines()
    for tbl, name, defn in (line.split(" :: ", 2),)
)


def _build_preflight_published_do() -> str:
    checks: list[str] = [
        """    SELECT string_agg(format('(release_id=%s, ars=%L, slug=%L)', release_id, ars, slug), ', ' ORDER BY release_id, ars, slug)
    INTO bad FROM published.wahlen_election WHERE runs_after_slug = slug;
    IF bad IS NOT NULL THEN
        RAISE EXCEPTION 'Cannot upgrade migration 0049: published.wahlen_election violates ck_pub_wahlen_election_runs_after_not_self: %.', bad;
    END IF;""",
        """    SELECT string_agg(format('(release_id=%s, ars=%L, election_slug=%L, unit_key=%L, contest_kind=%L, contest_position=%s, option_position=%s)',
           release_id, ars, election_slug, unit_key, contest_kind, contest_position, option_position), ', '
           ORDER BY release_id, ars, election_slug, unit_key, contest_kind, contest_position, option_position)
    INTO bad FROM published.wahlen_vote WHERE votes IS NULL AND printed_share IS NULL;
    IF bad IS NOT NULL THEN
        RAISE EXCEPTION 'Cannot upgrade migration 0049: published.wahlen_vote rows have neither votes nor printed_share: %.', bad;
    END IF;""",
    ]
    for tbl, name, defn in _PUBLISHED_CONSTRAINTS:
        if not defn.startswith("FOREIGN KEY"):
            continue
        lhs, rhs = defn.split(") REFERENCES ", 1)
        lcols = [c.strip() for c in lhs.split("(", 1)[1].split(",")]
        ptbl, ptail = rhs.split(" (", 1)
        pcols = [c.strip() for c in ptail.split(")", 1)[0].split(",")]
        fmt = ", ".join(f"{c}=%s" for c in lcols)
        args = ", ".join(f"c.{c}" for c in lcols)
        on_cond = " AND ".join(f"p.{pc} = c.{lc}" for lc, pc in zip(lcols, pcols, strict=True))
        not_null = " AND ".join(f"c.{lc} IS NOT NULL" for lc in lcols)
        checks.append(
            f"    SELECT string_agg(format('({fmt})', {args}), ', ' ORDER BY {args})\n"
            f"    INTO bad FROM {tbl} c LEFT JOIN {ptbl} p ON {on_cond}\n"
            f"    WHERE {not_null} AND p.{pcols[0]} IS NULL;\n"
            f"    IF bad IS NOT NULL THEN\n"
            f"        RAISE EXCEPTION 'Cannot upgrade migration 0049: {tbl} violates {name}: %.', bad;\n"
            f"    END IF;"
        )
    return "DO $$\nDECLARE\n    bad text;\nBEGIN\n" + "\n".join(checks) + "\nEND\n$$"


_PREFLIGHT_PUBLISHED_DO = _build_preflight_published_do()

_UPGRADE_DDL: tuple[str, ...] = (
    "SET LOCAL ROLE malenter_owner",
    _PREFLIGHT_INTEGRITY_DO,
    _PREFLIGHT_PUBLISHED_DO,
    # 1. wahlen.election: same-municipality predecessor FK
    "ALTER TABLE wahlen.election ADD CONSTRAINT uq_wahlen_election_id_area UNIQUE (id, area_id)",
    "ALTER TABLE wahlen.election DROP CONSTRAINT IF EXISTS election_runs_after_id_fkey",
    "ALTER TABLE wahlen.election ADD CONSTRAINT fk_wahlen_election_runs_after_same_area FOREIGN KEY (runs_after_id, area_id) REFERENCES wahlen.election (id, area_id)",
    # 2. wahlen.load: carry municipality_id and per-load source metadata (shared core.document stays immutable)
    "ALTER TABLE wahlen.load ADD COLUMN municipality_id integer",
    "ALTER TABLE wahlen.load ADD COLUMN source_id text REFERENCES core.source (id)",
    "ALTER TABLE wahlen.load ADD COLUMN source_title text",
    "ALTER TABLE wahlen.load ADD COLUMN official_url text",
    "ALTER TABLE wahlen.load ADD COLUMN fetched_at timestamptz",
    "UPDATE wahlen.load l SET municipality_id = e.area_id, source_id = d.source_id, source_title = d.title, official_url = d.official_url, fetched_at = d.fetched_at FROM wahlen.election e, core.document d WHERE e.id = l.election_id AND d.id = l.document_id",
    "ALTER TABLE wahlen.load ALTER COLUMN municipality_id SET NOT NULL",
    "ALTER TABLE wahlen.load ALTER COLUMN source_id SET NOT NULL",
    "ALTER TABLE wahlen.load ALTER COLUMN source_title SET NOT NULL",
    "ALTER TABLE wahlen.load ALTER COLUMN official_url SET NOT NULL",
    "ALTER TABLE wahlen.load ALTER COLUMN fetched_at SET NOT NULL",
    "ALTER TABLE wahlen.load DROP CONSTRAINT IF EXISTS load_election_id_fkey",
    "ALTER TABLE wahlen.load ADD CONSTRAINT fk_wahlen_load_election_area FOREIGN KEY (election_id, municipality_id) REFERENCES wahlen.election (id, area_id)",
    "ALTER TABLE wahlen.load ADD CONSTRAINT uq_wahlen_load_id_municipality UNIQUE (id, municipality_id)",
    # 3. wahlen.contest: carry municipality_id tied to load
    "ALTER TABLE wahlen.contest ADD COLUMN municipality_id integer",
    "UPDATE wahlen.contest c SET municipality_id = l.municipality_id FROM wahlen.load l WHERE l.id = c.load_id",
    "ALTER TABLE wahlen.contest ALTER COLUMN municipality_id SET NOT NULL",
    "ALTER TABLE wahlen.contest DROP CONSTRAINT IF EXISTS contest_load_id_fkey",
    "ALTER TABLE wahlen.contest ADD CONSTRAINT fk_wahlen_contest_load_municipality FOREIGN KEY (load_id, municipality_id) REFERENCES wahlen.load (id, municipality_id)",
    "ALTER TABLE wahlen.contest ADD CONSTRAINT uq_wahlen_contest_id_load UNIQUE (id, load_id)",
    "ALTER TABLE wahlen.contest ADD CONSTRAINT uq_wahlen_contest_id_load_municipality UNIQUE (id, load_id, municipality_id)",
    # 4. wahlen.unit: carry municipality_id tied to load
    "ALTER TABLE wahlen.unit ADD COLUMN municipality_id integer",
    "UPDATE wahlen.unit u SET municipality_id = l.municipality_id FROM wahlen.load l WHERE l.id = u.load_id",
    "ALTER TABLE wahlen.unit ALTER COLUMN municipality_id SET NOT NULL",
    "ALTER TABLE wahlen.unit DROP CONSTRAINT IF EXISTS unit_load_id_fkey",
    "ALTER TABLE wahlen.unit ADD CONSTRAINT fk_wahlen_unit_load_municipality FOREIGN KEY (load_id, municipality_id) REFERENCES wahlen.load (id, municipality_id)",
    "ALTER TABLE wahlen.unit ADD CONSTRAINT uq_wahlen_unit_id_load UNIQUE (id, load_id)",
    "ALTER TABLE wahlen.unit ADD CONSTRAINT uq_wahlen_unit_id_municipality UNIQUE (id, municipality_id)",
    # 5. wahlen.option: carry load_id and municipality_id tied to contest
    "ALTER TABLE wahlen.option ADD COLUMN load_id integer",
    "ALTER TABLE wahlen.option ADD COLUMN municipality_id integer",
    "UPDATE wahlen.option o SET load_id = c.load_id, municipality_id = c.municipality_id FROM wahlen.contest c WHERE c.id = o.contest_id",
    "ALTER TABLE wahlen.option ALTER COLUMN load_id SET NOT NULL",
    "ALTER TABLE wahlen.option ALTER COLUMN municipality_id SET NOT NULL",
    "ALTER TABLE wahlen.option DROP CONSTRAINT IF EXISTS option_contest_id_fkey",
    "ALTER TABLE wahlen.option ADD CONSTRAINT fk_wahlen_option_contest_load_municipality FOREIGN KEY (contest_id, load_id, municipality_id) REFERENCES wahlen.contest (id, load_id, municipality_id)",
    "ALTER TABLE wahlen.option ADD CONSTRAINT uq_wahlen_option_id_load UNIQUE (id, load_id)",
    # 6. wahlen.turnout: tie unit and contest to the same load
    "ALTER TABLE wahlen.turnout ADD COLUMN load_id integer",
    "UPDATE wahlen.turnout t SET load_id = u.load_id FROM wahlen.unit u WHERE u.id = t.unit_id",
    "ALTER TABLE wahlen.turnout ALTER COLUMN load_id SET NOT NULL",
    "ALTER TABLE wahlen.turnout DROP CONSTRAINT IF EXISTS turnout_unit_id_fkey",
    "ALTER TABLE wahlen.turnout DROP CONSTRAINT IF EXISTS turnout_contest_id_fkey",
    "ALTER TABLE wahlen.turnout ADD CONSTRAINT fk_wahlen_turnout_unit_load FOREIGN KEY (unit_id, load_id) REFERENCES wahlen.unit (id, load_id)",
    "ALTER TABLE wahlen.turnout ADD CONSTRAINT fk_wahlen_turnout_contest_load FOREIGN KEY (contest_id, load_id) REFERENCES wahlen.contest (id, load_id)",
    # 7. wahlen.vote: tie unit and option to the same load and refuse empty votes
    "ALTER TABLE wahlen.vote ADD COLUMN load_id integer",
    "UPDATE wahlen.vote v SET load_id = u.load_id FROM wahlen.unit u WHERE u.id = v.unit_id",
    "ALTER TABLE wahlen.vote ALTER COLUMN load_id SET NOT NULL",
    "ALTER TABLE wahlen.vote DROP CONSTRAINT IF EXISTS vote_unit_id_fkey",
    "ALTER TABLE wahlen.vote DROP CONSTRAINT IF EXISTS vote_option_id_fkey",
    "ALTER TABLE wahlen.vote ADD CONSTRAINT fk_wahlen_vote_unit_load FOREIGN KEY (unit_id, load_id) REFERENCES wahlen.unit (id, load_id)",
    "ALTER TABLE wahlen.vote ADD CONSTRAINT fk_wahlen_vote_option_load FOREIGN KEY (option_id, load_id) REFERENCES wahlen.option (id, load_id)",
    "ALTER TABLE wahlen.vote ADD CONSTRAINT ck_wahlen_vote_has_value CHECK (votes IS NOT NULL OR printed_share IS NOT NULL)",
    # 8. wahlen.seat: tie option and optional unit to seat.load_id
    "ALTER TABLE wahlen.seat DROP CONSTRAINT IF EXISTS seat_option_id_fkey",
    "ALTER TABLE wahlen.seat DROP CONSTRAINT IF EXISTS seat_unit_id_fkey",
    "ALTER TABLE wahlen.seat ADD CONSTRAINT fk_wahlen_seat_option_load FOREIGN KEY (option_id, load_id) REFERENCES wahlen.option (id, load_id)",
    "ALTER TABLE wahlen.seat ADD CONSTRAINT fk_wahlen_seat_unit_load FOREIGN KEY (unit_id, load_id) REFERENCES wahlen.unit (id, load_id)",
    # 9. wahlen.place + wahlen.place_unit: tie place and unit to the same municipality
    "ALTER TABLE wahlen.place ADD CONSTRAINT uq_wahlen_place_id_municipality UNIQUE (id, municipality_id)",
    "ALTER TABLE wahlen.place_unit ADD COLUMN municipality_id integer",
    "UPDATE wahlen.place_unit pu SET municipality_id = p.municipality_id FROM wahlen.place p WHERE p.id = pu.place_id",
    "ALTER TABLE wahlen.place_unit ALTER COLUMN municipality_id SET NOT NULL",
    "ALTER TABLE wahlen.place_unit DROP CONSTRAINT IF EXISTS place_unit_place_id_fkey",
    "ALTER TABLE wahlen.place_unit DROP CONSTRAINT IF EXISTS place_unit_unit_id_fkey",
    "ALTER TABLE wahlen.place_unit ADD CONSTRAINT fk_wahlen_place_unit_place_municipality FOREIGN KEY (place_id, municipality_id) REFERENCES wahlen.place (id, municipality_id)",
    "ALTER TABLE wahlen.place_unit ADD CONSTRAINT fk_wahlen_place_unit_unit_municipality FOREIGN KEY (unit_id, municipality_id) REFERENCES wahlen.unit (id, municipality_id)",
    # 10. wahlen.reference_vote: tie to wahlen.reference_turnout
    "ALTER TABLE wahlen.reference_vote ADD CONSTRAINT fk_wahlen_ref_vote_turnout FOREIGN KEY (reference_load_id, contest_kind, contest_position, basis) REFERENCES wahlen.reference_turnout (reference_load_id, contest_kind, contest_position, basis)",
    # 11. wahlen.party: surrogate PK, owner_area_id, is_local, in-place split, scoped successor FKs
    "ALTER TABLE wahlen.option DROP CONSTRAINT IF EXISTS option_party_key_fkey",
    "ALTER TABLE wahlen.party DROP CONSTRAINT IF EXISTS party_successor_of_fkey",
    "ALTER TABLE wahlen.party DROP CONSTRAINT IF EXISTS ck_wahlen_party_successor_not_self",
    "ALTER TABLE wahlen.party DROP CONSTRAINT IF EXISTS party_pkey",
    "ALTER TABLE wahlen.party ADD COLUMN id serial NOT NULL",
    "ALTER TABLE wahlen.party ADD COLUMN owner_area_id integer REFERENCES core.area (id)",
    "ALTER TABLE wahlen.party ADD COLUMN is_local boolean",
    "ALTER TABLE wahlen.party ADD COLUMN successor_of_id integer",
    "ALTER TABLE wahlen.party ADD COLUMN successor_is_local boolean",
    "ALTER TABLE wahlen.party ADD COLUMN successor_owner_area_id integer REFERENCES core.area (id)",
    f"UPDATE wahlen.party SET is_local = false WHERE key = ANY({_NATIONAL_KEYS_ARRAY_SQL})",
    _PREFLIGHT_PARTY_DO,
    """
    WITH RECURSIVE party_owners AS (
        SELECT DISTINCT o.party_key AS key, o.municipality_id AS owner_area_id
        FROM wahlen.option o
        JOIN wahlen.party p ON p.key = o.party_key
        WHERE p.is_local IS NULL
        UNION
        SELECT p.successor_of AS key, po.owner_area_id
        FROM party_owners po
        JOIN wahlen.party p ON p.key = po.key
        JOIN wahlen.party pred ON pred.key = p.successor_of
        WHERE pred.is_local IS NULL
    )
    DELETE FROM wahlen.party p
    WHERE p.is_local IS NULL
      AND NOT EXISTS (SELECT 1 FROM party_owners po WHERE po.key = p.key)
    """,
    """
    WITH RECURSIVE party_owners AS (
        SELECT DISTINCT o.party_key AS key, o.municipality_id AS owner_area_id
        FROM wahlen.option o
        JOIN wahlen.party p ON p.key = o.party_key
        WHERE p.is_local IS NULL
        UNION
        SELECT p.successor_of AS key, po.owner_area_id
        FROM party_owners po
        JOIN wahlen.party p ON p.key = po.key
        JOIN wahlen.party pred ON pred.key = p.successor_of
        WHERE pred.is_local IS NULL
    ),
    first_owner AS (
        SELECT key, min(owner_area_id) AS owner_area_id FROM party_owners GROUP BY key
    )
    UPDATE wahlen.party p SET owner_area_id = fo.owner_area_id, is_local = true
    FROM first_owner fo WHERE p.key = fo.key AND p.is_local IS NULL
    """,
    """
    WITH RECURSIVE party_owners AS (
        SELECT DISTINCT o.party_key AS key, o.municipality_id AS owner_area_id
        FROM wahlen.option o
        JOIN wahlen.party p ON p.key = o.party_key
        WHERE p.is_local IS TRUE
        UNION
        SELECT p.successor_of AS key, po.owner_area_id
        FROM party_owners po
        JOIN wahlen.party p ON p.key = po.key
        JOIN wahlen.party pred ON pred.key = p.successor_of
        WHERE pred.is_local IS TRUE
    )
    INSERT INTO wahlen.party (key, name, short_name, kind, successor_of, evidence, owner_area_id, is_local)
    SELECT p.key, p.name, p.short_name, p.kind, p.successor_of, p.evidence, po.owner_area_id, true
    FROM party_owners po
    JOIN wahlen.party p ON p.key = po.key AND p.is_local IS TRUE
    WHERE po.owner_area_id <> p.owner_area_id
    ORDER BY po.key, po.owner_area_id
    """,
    """
    UPDATE wahlen.party p
    SET successor_of_id = pred.id, successor_is_local = pred.is_local, successor_owner_area_id = pred.owner_area_id
    FROM wahlen.party pred
    WHERE p.successor_of IS NOT NULL AND pred.key = p.successor_of
      AND (NOT pred.is_local OR (p.is_local AND pred.owner_area_id = p.owner_area_id))
    """,
    "ALTER TABLE wahlen.party ALTER COLUMN is_local SET NOT NULL",
    "ALTER TABLE wahlen.party DROP COLUMN successor_of",
    "ALTER TABLE wahlen.party ADD CONSTRAINT party_pkey PRIMARY KEY (id)",
    "ALTER TABLE wahlen.party ADD CONSTRAINT uq_wahlen_party_owner_key UNIQUE NULLS NOT DISTINCT (owner_area_id, key)",
    "ALTER TABLE wahlen.party ADD CONSTRAINT uq_wahlen_party_id_is_local UNIQUE (id, is_local)",
    "ALTER TABLE wahlen.party ADD CONSTRAINT uq_wahlen_party_id_owner UNIQUE (id, owner_area_id)",
    "ALTER TABLE wahlen.party ADD CONSTRAINT ck_wahlen_party_owner_local CHECK ((NOT is_local AND owner_area_id IS NULL) OR (is_local AND owner_area_id IS NOT NULL))",
    "ALTER TABLE wahlen.party ADD CONSTRAINT ck_wahlen_party_successor_not_self CHECK (successor_of_id IS NULL OR successor_of_id <> id)",
    "ALTER TABLE wahlen.party ADD CONSTRAINT ck_wahlen_party_successor_scope CHECK ((successor_of_id IS NULL AND successor_is_local IS NULL AND successor_owner_area_id IS NULL) OR (successor_of_id IS NOT NULL AND successor_is_local IS NOT NULL AND ((NOT successor_is_local AND successor_owner_area_id IS NULL) OR (successor_is_local AND is_local AND successor_owner_area_id IS NOT NULL AND successor_owner_area_id = owner_area_id))))",
    "ALTER TABLE wahlen.party ADD CONSTRAINT fk_wahlen_party_successor_local FOREIGN KEY (successor_of_id, successor_is_local) REFERENCES wahlen.party (id, is_local)",
    "ALTER TABLE wahlen.party ADD CONSTRAINT fk_wahlen_party_successor_owner FOREIGN KEY (successor_of_id, successor_owner_area_id) REFERENCES wahlen.party (id, owner_area_id)",
    # 12. wahlen.option: switch party_key to scoped (party_id, party_is_local, party_owner_area_id)
    "ALTER TABLE wahlen.option ADD COLUMN party_id integer",
    "ALTER TABLE wahlen.option ADD COLUMN party_is_local boolean",
    "ALTER TABLE wahlen.option ADD COLUMN party_owner_area_id integer REFERENCES core.area (id)",
    """
    UPDATE wahlen.option o
    SET party_id = pt.id, party_is_local = pt.is_local, party_owner_area_id = pt.owner_area_id
    FROM wahlen.party pt
    WHERE o.party_key IS NOT NULL AND pt.key = o.party_key
      AND (NOT pt.is_local OR pt.owner_area_id = o.municipality_id)
    """,
    "ALTER TABLE wahlen.option DROP COLUMN party_key",
    "ALTER TABLE wahlen.option ADD CONSTRAINT ck_wahlen_option_party_scope CHECK ((party_id IS NULL AND party_is_local IS NULL AND party_owner_area_id IS NULL) OR (party_id IS NOT NULL AND party_is_local IS NOT NULL AND ((NOT party_is_local AND party_owner_area_id IS NULL) OR (party_is_local AND party_owner_area_id IS NOT NULL AND party_owner_area_id = municipality_id))))",
    "ALTER TABLE wahlen.option ADD CONSTRAINT fk_wahlen_option_party_local FOREIGN KEY (party_id, party_is_local) REFERENCES wahlen.party (id, is_local)",
    "ALTER TABLE wahlen.option ADD CONSTRAINT fk_wahlen_option_party_owner FOREIGN KEY (party_id, party_owner_area_id) REFERENCES wahlen.party (id, owner_area_id)",
    # 13. published.wahlen_*: composite FKs and non-empty vote CHECK (zero column changes)
    *(
        f"ALTER TABLE {tbl} ADD CONSTRAINT {name} {defn}"
        for tbl, name, defn in _PUBLISHED_CONSTRAINTS
    ),
)

_COMMENTS_UPGRADE = """
election.runs_after_id :: The election of the same kind and municipality its changes are measured against; null for the first, and where the one between is missing.
party.id :: Key of the row, written by the database.
party.owner_area_id :: Municipality in `core.area` whose `parties.toml` declares this local identity; null for nationwide identities shipped with the package.
party.is_local :: True for an instance-owned local identity (`owner_area_id` set); false for a nationwide identity (`owner_area_id` null).
party.successor_of_id :: The identity it continues, where the predecessor is kept apart; a local identity may continue a nationwide one or another local one of the same municipality, never a stranger, and a nationwide identity never continues a local one.
party.successor_is_local :: Scope flag mirroring the referenced predecessor's `is_local`; null when `successor_of_id` is null.
party.successor_owner_area_id :: Owner area mirroring the referenced predecessor's `owner_area_id` (equals `owner_area_id` for local predecessors, null for nationwide predecessors or when `successor_of_id` is null).
load.municipality_id :: The municipality (`wahlen.election.area_id`) the loaded election belongs to.
load.source_id :: Publisher entry in `core.source` declared by this municipality for this load.
load.source_title :: Document title declared by this municipality in `elections/sources.toml` for this load.
load.official_url :: Official publisher URL declared by this municipality in `elections/sources.toml` for this load.
load.fetched_at :: Retrieval timestamp declared by this municipality for this load (keeps shared `core.document` rows isolated across municipalities).
contest.municipality_id :: The municipality (`wahlen.load.municipality_id`) this contest belongs to.
option.load_id :: The reading (`wahlen.contest.load_id`) this option belongs to.
option.municipality_id :: The municipality (`wahlen.contest.municipality_id`) this option belongs to.
option.party_id :: The party or local voter-group row in `wahlen.party`; null for an independent candidate, an answer and a group. Every null is named in the check `options_mapped`.
option.party_is_local :: Scope flag mirroring `wahlen.party.is_local` for `party_id`; null when `party_id` is null.
option.party_owner_area_id :: Owner area mirroring `wahlen.party.owner_area_id` (`municipality_id` for a local party, null for a nationwide party or when `party_id` is null).
unit.municipality_id :: The municipality (`wahlen.load.municipality_id`) this unit belongs to.
turnout.load_id :: The reading shared by `unit_id` and `contest_id`.
vote.load_id :: The reading shared by `unit_id` and `option_id`.
place_unit.municipality_id :: The municipality shared by `place_id` and `unit_id`.
"""


def _comment_statements(block: str) -> tuple[str, ...]:
    out: list[str] = []
    for line in block.strip().splitlines():
        target, text = line.split(" :: ", 1)
        escaped = text.replace("'", "''").replace(":", r"\:")
        out.append(f"COMMENT ON COLUMN wahlen.{target} IS '{escaped}'")
    return tuple(out)


UPGRADE_STATEMENTS: tuple[str, ...] = (
    *_UPGRADE_DDL,
    *_comment_statements(_COMMENTS_UPGRADE),
    "RESET ROLE",
)

DOWNGRADE_STATEMENTS: tuple[str, ...] = (
    "SET LOCAL ROLE malenter_owner",
    _DOWNGRADE_PARTY_CHECK_DO,
    *(
        f"ALTER TABLE {tbl} DROP CONSTRAINT IF EXISTS {name}"
        for tbl, name, _ in reversed(_PUBLISHED_CONSTRAINTS)
    ),
    # Restore wahlen.option.party_key and wahlen.party PK(key)
    "ALTER TABLE wahlen.option DROP CONSTRAINT IF EXISTS fk_wahlen_option_party_owner",
    "ALTER TABLE wahlen.option DROP CONSTRAINT IF EXISTS fk_wahlen_option_party_local",
    "ALTER TABLE wahlen.option DROP CONSTRAINT IF EXISTS ck_wahlen_option_party_scope",
    "ALTER TABLE wahlen.option ADD COLUMN party_key text",
    "UPDATE wahlen.option o SET party_key = pt.key FROM wahlen.party pt WHERE pt.id = o.party_id",
    "ALTER TABLE wahlen.option DROP COLUMN party_owner_area_id",
    "ALTER TABLE wahlen.option DROP COLUMN party_is_local",
    "ALTER TABLE wahlen.option DROP COLUMN party_id",
    "ALTER TABLE wahlen.party DROP CONSTRAINT IF EXISTS fk_wahlen_party_successor_owner",
    "ALTER TABLE wahlen.party DROP CONSTRAINT IF EXISTS fk_wahlen_party_successor_local",
    "ALTER TABLE wahlen.party DROP CONSTRAINT IF EXISTS ck_wahlen_party_successor_scope",
    "ALTER TABLE wahlen.party DROP CONSTRAINT IF EXISTS ck_wahlen_party_successor_not_self",
    "ALTER TABLE wahlen.party DROP CONSTRAINT IF EXISTS ck_wahlen_party_owner_local",
    "ALTER TABLE wahlen.party DROP CONSTRAINT IF EXISTS uq_wahlen_party_id_owner",
    "ALTER TABLE wahlen.party DROP CONSTRAINT IF EXISTS uq_wahlen_party_id_is_local",
    "ALTER TABLE wahlen.party DROP CONSTRAINT IF EXISTS uq_wahlen_party_owner_key",
    "ALTER TABLE wahlen.party DROP CONSTRAINT IF EXISTS party_pkey",
    "ALTER TABLE wahlen.party ADD COLUMN successor_of text",
    "UPDATE wahlen.party p SET successor_of = pred.key FROM wahlen.party pred WHERE pred.id = p.successor_of_id",
    "ALTER TABLE wahlen.party DROP COLUMN successor_owner_area_id",
    "ALTER TABLE wahlen.party DROP COLUMN successor_is_local",
    "ALTER TABLE wahlen.party DROP COLUMN successor_of_id",
    "ALTER TABLE wahlen.party DROP COLUMN is_local",
    "ALTER TABLE wahlen.party DROP COLUMN owner_area_id",
    "ALTER TABLE wahlen.party DROP COLUMN id",
    "ALTER TABLE wahlen.party ADD CONSTRAINT party_pkey PRIMARY KEY (key)",
    "ALTER TABLE wahlen.party ADD CONSTRAINT party_successor_of_fkey FOREIGN KEY (successor_of) REFERENCES wahlen.party (key)",
    "ALTER TABLE wahlen.party ADD CONSTRAINT ck_wahlen_party_successor_not_self CHECK (successor_of IS NULL OR successor_of <> key)",
    "ALTER TABLE wahlen.option ADD CONSTRAINT option_party_key_fkey FOREIGN KEY (party_key) REFERENCES wahlen.party (key)",
    # Restore internal wahlen.* single-column FKs and drop added load_id/municipality_id columns
    "ALTER TABLE wahlen.reference_vote DROP CONSTRAINT IF EXISTS fk_wahlen_ref_vote_turnout",
    "ALTER TABLE wahlen.place_unit DROP CONSTRAINT IF EXISTS fk_wahlen_place_unit_unit_municipality",
    "ALTER TABLE wahlen.place_unit DROP CONSTRAINT IF EXISTS fk_wahlen_place_unit_place_municipality",
    "ALTER TABLE wahlen.place_unit DROP COLUMN municipality_id",
    "ALTER TABLE wahlen.place_unit ADD CONSTRAINT place_unit_place_id_fkey FOREIGN KEY (place_id) REFERENCES wahlen.place (id)",
    "ALTER TABLE wahlen.place_unit ADD CONSTRAINT place_unit_unit_id_fkey FOREIGN KEY (unit_id) REFERENCES wahlen.unit (id)",
    "ALTER TABLE wahlen.place DROP CONSTRAINT IF EXISTS uq_wahlen_place_id_municipality",
    "ALTER TABLE wahlen.seat DROP CONSTRAINT IF EXISTS fk_wahlen_seat_unit_load",
    "ALTER TABLE wahlen.seat DROP CONSTRAINT IF EXISTS fk_wahlen_seat_option_load",
    "ALTER TABLE wahlen.seat ADD CONSTRAINT seat_option_id_fkey FOREIGN KEY (option_id) REFERENCES wahlen.option (id)",
    "ALTER TABLE wahlen.seat ADD CONSTRAINT seat_unit_id_fkey FOREIGN KEY (unit_id) REFERENCES wahlen.unit (id)",
    "ALTER TABLE wahlen.vote DROP CONSTRAINT IF EXISTS ck_wahlen_vote_has_value",
    "ALTER TABLE wahlen.vote DROP CONSTRAINT IF EXISTS fk_wahlen_vote_option_load",
    "ALTER TABLE wahlen.vote DROP CONSTRAINT IF EXISTS fk_wahlen_vote_unit_load",
    "ALTER TABLE wahlen.vote DROP COLUMN load_id",
    "ALTER TABLE wahlen.vote ADD CONSTRAINT vote_unit_id_fkey FOREIGN KEY (unit_id) REFERENCES wahlen.unit (id)",
    "ALTER TABLE wahlen.vote ADD CONSTRAINT vote_option_id_fkey FOREIGN KEY (option_id) REFERENCES wahlen.option (id)",
    "ALTER TABLE wahlen.turnout DROP CONSTRAINT IF EXISTS fk_wahlen_turnout_contest_load",
    "ALTER TABLE wahlen.turnout DROP CONSTRAINT IF EXISTS fk_wahlen_turnout_unit_load",
    "ALTER TABLE wahlen.turnout DROP COLUMN load_id",
    "ALTER TABLE wahlen.turnout ADD CONSTRAINT turnout_unit_id_fkey FOREIGN KEY (unit_id) REFERENCES wahlen.unit (id)",
    "ALTER TABLE wahlen.turnout ADD CONSTRAINT turnout_contest_id_fkey FOREIGN KEY (contest_id) REFERENCES wahlen.contest (id)",
    "ALTER TABLE wahlen.option DROP CONSTRAINT IF EXISTS uq_wahlen_option_id_load",
    "ALTER TABLE wahlen.option DROP CONSTRAINT IF EXISTS fk_wahlen_option_contest_load_municipality",
    "ALTER TABLE wahlen.option DROP COLUMN municipality_id",
    "ALTER TABLE wahlen.option DROP COLUMN load_id",
    "ALTER TABLE wahlen.option ADD CONSTRAINT option_contest_id_fkey FOREIGN KEY (contest_id) REFERENCES wahlen.contest (id)",
    "ALTER TABLE wahlen.unit DROP CONSTRAINT IF EXISTS uq_wahlen_unit_id_municipality",
    "ALTER TABLE wahlen.unit DROP CONSTRAINT IF EXISTS uq_wahlen_unit_id_load",
    "ALTER TABLE wahlen.unit DROP CONSTRAINT IF EXISTS fk_wahlen_unit_load_municipality",
    "ALTER TABLE wahlen.unit DROP COLUMN municipality_id",
    "ALTER TABLE wahlen.unit ADD CONSTRAINT unit_load_id_fkey FOREIGN KEY (load_id) REFERENCES wahlen.load (id)",
    "ALTER TABLE wahlen.contest DROP CONSTRAINT IF EXISTS uq_wahlen_contest_id_load_municipality",
    "ALTER TABLE wahlen.contest DROP CONSTRAINT IF EXISTS uq_wahlen_contest_id_load",
    "ALTER TABLE wahlen.contest DROP CONSTRAINT IF EXISTS fk_wahlen_contest_load_municipality",
    "ALTER TABLE wahlen.contest DROP COLUMN municipality_id",
    "ALTER TABLE wahlen.contest ADD CONSTRAINT contest_load_id_fkey FOREIGN KEY (load_id) REFERENCES wahlen.load (id)",
    "ALTER TABLE wahlen.load DROP CONSTRAINT IF EXISTS uq_wahlen_load_id_municipality",
    "ALTER TABLE wahlen.load DROP CONSTRAINT IF EXISTS fk_wahlen_load_election_area",
    "ALTER TABLE wahlen.load DROP COLUMN fetched_at",
    "ALTER TABLE wahlen.load DROP COLUMN official_url",
    "ALTER TABLE wahlen.load DROP COLUMN source_title",
    "ALTER TABLE wahlen.load DROP COLUMN source_id",
    "ALTER TABLE wahlen.load DROP COLUMN municipality_id",
    "ALTER TABLE wahlen.load ADD CONSTRAINT load_election_id_fkey FOREIGN KEY (election_id) REFERENCES wahlen.election (id)",
    "ALTER TABLE wahlen.election DROP CONSTRAINT IF EXISTS fk_wahlen_election_runs_after_same_area",
    "ALTER TABLE wahlen.election ADD CONSTRAINT election_runs_after_id_fkey FOREIGN KEY (runs_after_id) REFERENCES wahlen.election (id)",
    "ALTER TABLE wahlen.election DROP CONSTRAINT IF EXISTS uq_wahlen_election_id_area",
    "COMMENT ON COLUMN wahlen.election.runs_after_id IS 'The election of the same kind its changes are measured against; null for the first, and where the one between is missing.'",
    "COMMENT ON COLUMN wahlen.party.successor_of IS 'The identity it continues, where the predecessor is kept apart; a line over the years never joins the two by itself.'",
    "COMMENT ON COLUMN wahlen.option.party_key IS 'The identity behind it; null for an independent candidate, an answer and a group. Every null is named in the check `options_mapped`.'",
    "RESET ROLE",
)


def upgrade() -> None:
    """Scope local wahlen.party identities per municipality and enforce load/municipality FKs."""
    for statement in UPGRADE_STATEMENTS:
        op.execute(statement)


def downgrade() -> None:
    """Restore revision 0048 party keys and single-column FKs (stops on duplicate party keys)."""
    for statement in DOWNGRADE_STATEMENTS:
        op.execute(statement)
