import asyncio, json, time
from pathlib import Path
from edu import llm
from lib import Library
import place

SYS = Path("prompts/locate_scaffold.md").read_text()

class LocateS(place.Locate):
    scaffold: list[str]

async def one(lib_path, text):
    lib = Library.load(Path(lib_path))
    prompt = place.locate_prompt(lib, text, lib.outline())
    t0 = time.monotonic()
    d = await llm.structured(label="scaffold", system=SYS, prompt=prompt, schema=LocateS, effort="medium", timeout_s=600)
    return text, d.action, d.anchor_id and lib.path_str(d.anchor_id), d.scaffold, d.topic_title, round(time.monotonic() - t0, 1)

async def main():
    jobs = [one("runs/eval/lib_10.json", t) for t in ("Photosynthesis", "The Krebs cycle", "Plate tectonics", "Behavioral economics")]
    jobs.append(one("runs/eval/lib_0.json", "Wine"))
    for r in await asyncio.gather(*jobs):
        print(r)

asyncio.run(main())
