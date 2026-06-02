import re
import math
from collections import Counter

try:
    import fitz  # PyMuPDF
except ImportError:
    fitz = None

try:
    import docx
except ImportError:
    docx = None

def extract_text_from_pdf(pdf_path: str) -> str:
    """Extrae texto de un archivo PDF usando PyMuPDF."""
    if not fitz:
        raise ImportError("PyMuPDF no está instalado. Ejecuta: pip install PyMuPDF")
    
    text = ""
    try:
        doc = fitz.open(pdf_path)
        for page in doc:
            text += page.get_text() + "\n"
        doc.close()
    except Exception as e:
        print(f"Error leyendo PDF: {e}")
    return text

def extract_text_from_docx(docx_path: str) -> str:
    """Extrae texto de un archivo Word usando python-docx."""
    if not docx:
        raise ImportError("python-docx no está instalado. Ejecuta: pip install python-docx")
    
    text = ""
    try:
        doc = docx.Document(docx_path)
        for para in doc.paragraphs:
            text += para.text + "\n"
    except Exception as e:
        print(f"Error leyendo Word: {e}")
    return text

def tokenize(text: str) -> list[str]:
    """Limpia y tokeniza un texto en palabras minúsculas, ignorando puntuación simple."""
    # Convertir a minúsculas y reemplazar separadores comunes con espacios
    text = text.lower()
    text = re.sub(r'[\n\t\r,.:;()\/\|-]', ' ', text)
    # Extraer palabras de 3 o más caracteres
    words = [w for w in text.split() if len(w) > 2]
    
    # Algunas stopwords muy básicas (se podría expandir o usar nltk/spacy)
    stopwords = {"and", "the", "for", "with", "this", "that", "from", "are", 
                 "was", "you", "your", "can", "will", "has", "have", "had", 
                 "what", "when", "where", "who", "but", "not", "only", "our",
                 "que", "los", "las", "por", "con", "para", "una", "uno", 
                 "del", "como", "mas", "sus", "sobre", "este", "esta", "estos"}
    
    return [w for w in words if w not in stopwords]

def calculate_match_percentage(cv_text: str, job_requirements: str) -> int:
    """
    Calcula un porcentaje básico de Match comparando las palabras clave
    del CV contra los Requisitos de la Oferta (usando Frecuencia de Términos).
    """
    if not cv_text or not job_requirements:
        return 0
        
    cv_tokens = set(tokenize(cv_text))
    req_tokens = tokenize(job_requirements)
    
    if not req_tokens:
        return 0
        
    req_counts = Counter(req_tokens)
    total_req_weight = sum(req_counts.values())
    
    if total_req_weight == 0:
        return 0
        
    match_weight = sum(count for word, count in req_counts.items() if word in cv_tokens)
    
    # Calcular porcentaje (0 a 100)
    score = (match_weight / total_req_weight) * 100
    
    # Penalizar ligeramente requisitos muy cortos para evitar falsos 100%
    if len(req_tokens) < 10:
        score *= 0.8
        
    # Las palabras clave de una vacante no cubren todo, así que escalamos un poco hacia arriba 
    # asumiendo que un "70% de matching estricto" es un "100% real"
    boosted_score = min(100, (score * 1.3))
    
    return int(boosted_score)
