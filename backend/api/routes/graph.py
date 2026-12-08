from fastapi import APIRouter

router = APIRouter(prefix="/graph",tags=["graph"])

@router.post("/ingest")
def ingest_graph():
    #a pdf is uploaded and that pdf should be ingested into graph
    # pdf can be uploaded by user or automatic agent
    #uploaded pdfs can be multiple so use a list and maintain a path
    #save the pdf as a source into database
    # delete the pdf from file space of server
    

