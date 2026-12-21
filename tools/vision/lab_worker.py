"""Vision lab runner on Aitor-PC: many meal jobs, models loaded once. Plain JSON on stdin and stdout.

Development only (tools/vision/lab.py). It runs the same worker.portions as the private worker, from a
separate folder whose model directories link to ~/atalaya-vision.
"""

import base64
import contextlib
import functools
import io
import json
import sys
import time

import advanced
import worker


def main():
    jobs = json.load(sys.stdin)
    with contextlib.redirect_stdout(sys.stderr):
        import torch
        from PIL import Image
        from transformers import Sam2Model, Sam2Processor

        free = torch.cuda.mem_get_info()[0] / 2**30
        print(f"free VRAM {free:.1f} GiB", file=sys.stderr)
        if free < 7:
            raise SystemExit("Not enough free VRAM for the lab")
        advanced.detector = functools.cache(advanced.detector)
        processor = Sam2Processor.from_pretrained(worker.SAM)
        model = Sam2Model.from_pretrained(worker.SAM).to("cuda").eval()
        answers = {}
        for name, job in jobs.items():
            images = []
            for frame in job["frames"]:
                with Image.open(io.BytesIO(base64.b64decode(frame))) as image:
                    images.append(image.convert("RGB"))
            started = time.monotonic()
            try:
                answer = worker.portions(images, job, processor, model, torch)
            except Exception as exc:  # report and continue with the next photo
                print(name, "failed", type(exc).__name__, exc, file=sys.stderr)
                answer = {}
            answer["seconds"] = round(time.monotonic() - started, 1)
            print(name, answer["seconds"], "s", file=sys.stderr)
            answers[name] = answer
    json.dump(answers, sys.stdout)


if __name__ == "__main__":
    main()
