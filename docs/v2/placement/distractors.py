"""Generate titles-only 3-level outlines for distractor subjects (scale test). Excludes food/drink, finance,
economics, tax, music, 3D printing, chemistry/materials, microbiology, nutrition so the eval's expected
placements stay valid."""
import asyncio, json, sys
from pathlib import Path
from pydantic import BaseModel
from edu import llm

SUBJECTS = """Astronomy; Cosmology; Classical mechanics; Electromagnetism; Quantum mechanics; Special and general relativity; Optics; Plate tectonics; Meteorology; Oceanography;
Volcanology; Ecology; Evolutionary biology; Genetics; Cell biology; Neuroscience; Immunology; Human anatomy; Botany; Zoology;
Paleontology; Linear algebra; Calculus; Probability theory; Statistics; Number theory; Graph theory; Topology; Abstract algebra; Differential equations;
Game theory; Cryptography; Information theory; Algorithms and data structures; Operating systems; Computer networks; Databases; Machine learning; Compilers; Computer graphics;
Distributed systems; Cybersecurity; Web development; Functional programming; Computer architecture; Electrical circuits; Control systems; Aerospace engineering; Structural engineering; Robotics;
Signal processing; Renewable energy; Automotive engineering; Nuclear engineering; Telecommunications; Ancient Rome; Ancient Greece; Ancient Egypt; Medieval Europe; The Renaissance;
World War I; World War II; The Cold War; History of China; History of Japan; The Ottoman Empire; The American Revolution; The French Revolution; History of India; Age of Exploration;
Philosophy of mind; Ethics; Formal logic; Epistemology; Stoicism; Existentialism; Linguistics; Comparative religion; Greek mythology; Norse mythology;
Art history; Architecture; Film studies; Poetry; Shakespeare; Russian literature; Cognitive psychology; Sociology; Anthropology; Political science;
International relations; Physical geography; Urban planning; Chess; Photography; Gardening; Running; Strength training; Yoga; Hiking and backpacking;
Sailing; Rock climbing; Woodworking; Car maintenance; Home electrical wiring; First aid; Birdwatching; Drawing; Public speaking; Spanish language;
Japanese language; Sleep science; Epidemiology; Climate science; Space exploration; Geology; Human physiology; Pharmacology; Knitting; Criminology"""
NAMES = [s.strip() for s in SUBJECTS.replace("\n", " ").split(";") if s.strip()]


class Area(BaseModel):
    title: str
    children: list[str]


class Subject(BaseModel):
    title: str
    summary: str
    areas: list[Area]


class Batch(BaseModel):
    subjects: list[Subject]


SYSTEM = ("You write compact table-of-contents outlines for an encyclopedia. For each subject: a one-sentence "
          "summary, 5 to 7 areas, and 4 to 6 sub-area titles per area (1 to 6 words each, standard names).")


async def one(i: int, names: list[str]) -> list[dict]:
    b = await llm.structured(label=f"distractors_{i}", system=SYSTEM, schema=Batch, effort="low", timeout_s=900,
                             prompt="Outline each of these subjects, in this order:\n" + "\n".join(names))
    return [s.model_dump() for s in b.subjects]


async def main():
    batches = [NAMES[i:i + 20] for i in range(0, len(NAMES), 20)]
    print(len(NAMES), "subjects in", len(batches), "batches")
    out = await asyncio.gather(*(one(i, b) for i, b in enumerate(batches)), return_exceptions=True)
    subjects = []
    for i, r in enumerate(out):
        if isinstance(r, Exception):
            print("batch", i, "failed:", r)
        else:
            subjects += r
    Path("runs/distractors.json").write_text(json.dumps(subjects, indent=1))
    print(len(subjects), "subjects,", sum(1 + len(s["areas"]) + sum(len(a["children"]) for a in s["areas"]) for s in subjects), "nodes")

asyncio.run(main())
