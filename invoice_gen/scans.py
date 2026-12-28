"""Optional offline image-only PDFs. Originals remain in pairs/."""
import hashlib
import shutil
import subprocess
from datetime import datetime, timezone
from io import BytesIO
from random import Random
from tempfile import TemporaryDirectory
from pathlib import Path
from fpdf import FPDF
from pypdf import PdfReader

LEVELS=("Digital","Leicht beeinträchtigt","Scan","Stark beeinträchtigt","Gemischt")


def raster(blob,dpi):
    if not shutil.which("pdftoppm"):
        raise ValueError("Bitte Poppler (pdftoppm) installieren oder Digital wählen.")
    with TemporaryDirectory() as tmp:
        base=Path(tmp)/"page"
        subprocess.run(["pdftoppm","-r",str(dpi),"-png","-",str(base)],input=blob,
                       timeout=60,check=True,stderr=subprocess.PIPE)
        for file in sorted(base.parent.glob("page-*.png")):
            yield file.read_bytes()


def degrade(blob,quality,seed):
    rng=Random(seed)
    level=rng.choice(LEVELS[:4]) if quality=="Gemischt" else quality
    if level not in LEVELS:
        raise ValueError("Bitte Dokumentenqualität prüfen.")
    meta=dict(level=level,seed=seed,source=hashlib.sha256(blob).hexdigest())
    if level=="Digital":
        return blob,meta
    from PIL import Image,ImageEnhance,ImageFilter
    import numpy as np
    noise=np.random.default_rng(seed)
    dpi,skew,blur,sigma,contrast,jpeg=[(145,.35,.35,3,.94,85),(115,.8,.55,6,.83,64),
                                        (88,1.5,.85,10,.70,42)][LEVELS.index(level)-1]
    angle=round(rng.uniform(-skew,skew),4)
    meta.update(dpi=dpi,angle=angle,blur=blur,sigma=sigma,contrast=contrast,jpeg=jpeg)
    pdf=FPDF()
    pdf.set_creation_date(datetime(2025,1,1,tzinfo=timezone.utc))
    for raw in raster(blob,dpi):
        im=Image.open(BytesIO(raw)).convert("L").rotate(angle,resample=Image.Resampling.BICUBIC,fillcolor=255)
        im=ImageEnhance.Contrast(im.filter(ImageFilter.GaussianBlur(blur))).enhance(contrast)
        a=np.asarray(im,dtype=np.float32)+noise.normal(0,sigma,(im.height,im.width))
        a*=np.linspace(.96,1.02,im.width)
        out=BytesIO()
        Image.fromarray(a.clip(0,255).astype("uint8")).save(out,"JPEG",quality=jpeg)
        pdf.add_page()
        pdf.image(out,0,0,210,297)
    data=bytes(pdf.output())
    reader=PdfReader(BytesIO(data))
    if len(reader.pages)!=len(PdfReader(BytesIO(blob)).pages) or any(p.extract_text().strip() for p in reader.pages):
        raise ValueError("Die Seiten- oder Textebenenprüfung ist fehlgeschlagen.")
    return data,meta


ROOT = Path(__file__).resolve().parents[1]


def ocr_command():
    modules = ROOT/"output/ocr/node_modules"
    if (shutil.which("node") and (modules/"tesseract.js").is_dir()
            and (modules/"@tesseract.js-data/deu/4.0.0/deu.traineddata.gz").is_file()):
        return ["node", str(ROOT/"scripts/ocr.cjs")]
    if shutil.which("tesseract"):
        return ["tesseract","stdin","stdout","-l","deu"]
    return None


def ocr(blob):
    command=ocr_command()
    if not command:
        raise ValueError("Bitte Tesseract mit deutschem Sprachpaket installieren.")
    return "\n".join(subprocess.run(command,input=image,capture_output=True,check=True,
                                     timeout=60).stdout.decode("utf-8") for image in raster(blob,220))
