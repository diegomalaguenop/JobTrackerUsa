from src.extractors import _parse_description_sections, extract_contact_info

def test_extract_contact():
    text = "Please reach out to hr@company.com or test.person@domain.co.uk if you have questions."
    contact = extract_contact_info(text)
    print("Extracted contact:", contact)
    assert contact == "hr@company.com" or contact == "test.person@domain.co.uk"

def test_parse_benefits():
    desc = """
    Job Summary: This is an amazing role.
    Responsibilities:
    - Do things
    Requirements:
    - 5 years of experience
    What we offer:
    - Dental insurance
    - Flexible hours
    About Us: We are a cool startup.
    """
    sections = _parse_description_sections(desc)
    print("Job Summary:", sections.get("job_summary"))
    print("Responsibilities:", sections.get("responsibilities"))
    print("Requirements:", sections.get("requirements"))
    print("Benefits:", sections.get("benefits"))
    assert "Dental insurance" in sections.get("benefits", "")

if __name__ == "__main__":
    test_extract_contact()
    test_parse_benefits()
    print("All tests passed!")
