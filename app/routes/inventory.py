import os
from fastapi import APIRouter, HTTPException, UploadFile, File
from fastapi.responses import FileResponse

from app.config import CSV_FILE, STATIC_DIR
from app.services.inventory import load_csv, save_csv
from app.services.status import update_models

router = APIRouter()


@router.post("/upload_csv")
async def upload_csv(file: UploadFile = File(...)):
    if not file.filename.endswith(".csv"):
        raise HTTPException(status_code=400, detail="Invalid file type")
    try:
        contents = await file.read()
        with open(CSV_FILE, "wb") as f:
            f.write(contents)
        load_csv()
        await update_models()
        return {"status": "CSV uploaded and processed"}
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))


@router.get("/get_csv")
async def get_csv():
    return FileResponse(
        CSV_FILE,
        media_type="text/csv",
        headers={
            "Cache-Control": "no-store, no-cache, must-revalidate",
            "Pragma": "no-cache",
            "Expires": "0",
        },
    )


@router.get("/edit_csv")
async def serve_edit_csv():
    return FileResponse(os.path.join(STATIC_DIR, "edit.html"))


@router.post("/edit_csv")
async def save_edited_csv(data: dict):
    try:
        rows = data.get("rows", [])
        if not rows or not all(isinstance(row, list) for row in rows):
            raise ValueError("Invalid data format")
        await save_csv(rows)
        load_csv()
        await update_models()
        return {"status": "saved"}
    except Exception as e:
        from fastapi.responses import JSONResponse
        return JSONResponse(content={"error": str(e)}, status_code=500)
