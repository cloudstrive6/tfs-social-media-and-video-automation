"""Selection and verification for Philippine Night City accountability stories only."""
from __future__ import annotations

import re

DESK = """For Night City verticals, prioritize the Philippine flood-control corruption scandal and
public works contracts. Also pursue graft at every level from barangay, municipal and city offices
to provinces, regions (including autonomous regions) and national government. Follow public money
through contractors, procurement, government corporations, enforcement and oversight.
Investigate political dynasties as a distinct subject. Map a family's documented offices and succession
across a city, province or region. Show how concentrated power affects competition, budgets, public
services or accountability only where records establish that connection. Include other corruption
issues such as conflicts of interest, kickbacks and misuse of public funds. Compare strength of
evidence, relevance to residents and what changed. Vary places outside Metro Manila, families,
institutions and levels of government. Apply the same standard across parties and administrations."""

VERIFY = """Use dated Philippine primary records and independent corroboration. Link each material
claim to its source. For flood control, trace a project ID, location, appropriation, award, payments,
completion claims and on-site findings where available. Keep those amounts and dates separate.
For political families, verify kinship independently of surnames, name offices and terms, distinguish
succession from concurrent seats, and give the total seats, geography and period before claiming
control. Holding office or being related does not establish misconduct. Map documented seats,
never depict an entire region as owned by one family on the strength of one locality.
Distinguish an allegation, hearing, audit observation, complaint, formal charge, judgment and final
conviction. Verify current appeals, dismissals, acquittals, responses and denials. Attribute contested
claims on first mention. No guilt by association. Apply these rules to the title, hook, narration,
maps, images and captions. If evidence is insufficient, narrow to a documented process or stop.
Never invent a victim, quote, finding or response. Show the consequence for residents."""

# Questions for a quiet news day, not assertions that a particular event took place.
QUESTIONS = (
    "How can residents check a Philippine flood-control contract against work on site?",
    "Which records show political family control of city offices over successive elections?",
    "Where can a barangay resident check procurement and audit findings?",
    "How can voters map political dynasties across a province and its municipalities?",
    "What distinguishes an audit finding from a graft conviction in the Philippines?",
    "How many elected offices does a political family hold across a region, and out of how many?",
    "What records can show a conflict of interest in a Philippine government contract?",
)

# Match leads in both reporting languages. Keywords route research only.
LEAD = re.compile(
    r"\b(?:flood[- ]control|ghost projects?|graft|corrupt(?:ion)?|kickbacks?|bribery|bribes?|"
    r"political (?:dynast(?:y|ies)|famil(?:y|ies)|clans?)|famil(?:y|ies) (?:in power|control)|"
    r"bid[- ]rigging|misuse of public funds|conflicts? of interest|plunder|malversation|"
    r"audit findings?|procurement irregularities|misappropriation|embezzlement|nepotism|money laundering|"
    r"audit observations?|(?:COA|audit) disallowances?|anti[- ]dynasty|dynastic|dinastiya(?:ng)?|"
    r"kor[au]ps(?:i)?yon|katiwalian(?:g)?|political family rule|procurement fraud|"
    r"(?:public works|government|contract|procurement) overpric(?:ed|ing)|"
    r"pandarambong|panunuhol|suhol|pamilyang politiko)\b", re.I)


def relevant(topic: dict) -> bool:
    return bool(LEAD.search(" ".join(str(topic.get(k) or "") for k in
                                     ("title", "angle", "working_title", "primary_keyword", "brief"))))


def instructions() -> str:
    return DESK + "\n" + VERIFY + "\nChoose a specific, documented issue and state the subject explicitly in the brief. If none is strong enough, use topic_id 0 and a question like:\n" + "\n".join(QUESTIONS)
