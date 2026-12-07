import pytest
from backend.lms_quiz_parser import (
    build_lms_style_blueprint,
    filter_duplicate_lms_questions,
    parse_moodle_quiz_html,
)
import backend.main as main_mod


SAMPLE_MOODLE_HTML = """<!DOCTYPE html>
<html lang="en">
<head>
  <title>Quiz 1: Attempt review | IIIT Dharwad</title>
  <link rel="canonical" href="https://learning.iiitdwd.ac.in/mod/quiz/review.php?attempt=12025&amp;cmid=3296" />
</head>
<body>
  <nav class="ba-crumb">
    <a href="https://learning.iiitdwd.ac.in/course/view.php?id=90">1.7 Introduction to AI in Healthcare</a>
  </nav>
  <h1 class="sa-qah-title">Quiz 1</h1>
  <div class="rui-quizreviewsummary">
    <div class="rui-infobox">
      <h5 class="rui-infobox-title">Status</h5>
      <div class="rui-infobox-content--small">Finished</div>
    </div>
    <div class="rui-infobox">
      <h5 class="rui-infobox-title">Duration</h5>
      <div class="rui-infobox-content--small">10 mins 42 secs</div>
    </div>
    <div class="rui-infobox">
      <h5 class="rui-infobox-title">Grade</h5>
      <div class="rui-infobox-content--small"><b>25.00</b> out of 25.00 (<b>100</b>%)</div>
    </div>
  </div>
  <div id="question-12194-1" class="que multichoice deferredfeedback correct">
    <div class="info">
      <h4>Question <span class="rui-qno">1</span></h4>
      <div class="state">Correct</div>
      <div class="grade">Mark 1.00 out of 1.00</div>
    </div>
    <div class="content">
      <div class="qtext"><p>Which chatbot developed in the 1960s laid the foundation for modern conversational AI?</p></div>
      <div class="answer">
        <div class="r0"><input type="radio" value="0" /><div data-region="answer-label"><span class="answernumber">a. </span><div><p>Watson</p></div></div></div>
        <div class="r1"><input type="radio" value="1" /><div data-region="answer-label"><span class="answernumber">b. </span><div><p>Shakey</p></div></div></div>
        <div class="r0 correct"><input type="radio" value="2" checked="checked" /><div data-region="answer-label"><span class="answernumber">c. </span><div><p>ELIZA</p></div></div></div>
        <div class="r1"><input type="radio" value="3" /><div data-region="answer-label"><span class="answernumber">d. </span><div><p>MYCIN</p></div></div></div>
      </div>
      <div class="feedback"><div class="rightanswer">The correct answer is: ELIZA</div></div>
    </div>
  </div>
  <div id="question-12194-13" class="que multichoice deferredfeedback incorrect">
    <div class="info">
      <h4>Question <span class="rui-qno">13</span></h4>
      <div class="state">Incorrect</div>
      <div class="grade">Mark 0.00 out of 1.00</div>
    </div>
    <div class="content">
      <div class="qtext"><p>What is the focus of Explainable AI (XAI)?</p></div>
      <div class="answer">
        <div class="r0 incorrect"><input type="radio" value="0" checked="checked" /><div data-region="answer-label"><span class="answernumber">a. </span><div><p>Data compression</p></div></div></div>
        <div class="r1"><input type="radio" value="1" /><div data-region="answer-label"><span class="answernumber">b. </span><div><p>Making AI decisions interpretable</p></div></div></div>
        <div class="r0"><input type="radio" value="2" /><div data-region="answer-label"><span class="answernumber">c. </span><div><p>Reducing cost</p></div></div></div>
        <div class="r1"><input type="radio" value="3" /><div data-region="answer-label"><span class="answernumber">d. </span><div><p class="MsoListParagraph"><!-- [if !supportLists]--><span>Making models <span>faster</span></span></p></div></div></div>
      </div>
      <div class="feedback"><div class="rightanswer">The correct answer is: Making AI decisions interpretable</div></div>
    </div>
  </div>
</body>
</html>
"""


def test_parse_moodle_quiz_html_extracts_questions_metadata_and_original_lms_tag():
    parsed = parse_moodle_quiz_html(SAMPLE_MOODLE_HTML)
    assert parsed["quiz_id"] == "lms_attempt_12025_cmid_3296"
    assert parsed["quiz_title"] == "Quiz 1"
    assert parsed["course_name"] == "1.7 Introduction to AI in Healthcare"
    assert parsed["source"] == "original_lms"
    assert parsed["is_original_lms"] is True
    assert parsed["source_label"] == "Original LMS"
    assert parsed["question_count"] == 2
    assert parsed["score"] == 1
    assert parsed["imported_answers"] == {"1": 2, "13": 0}
    assert parsed["lms_meta"]["duration"] == "10 mins 42 secs"
    assert "25.00" in parsed["lms_meta"]["grade"]

    q1, q13 = parsed["quiz_data"]["questions"]
    assert q1["id"] == 1
    assert q1["options"] == ["Watson", "Shakey", "ELIZA", "MYCIN"]
    assert q1["correct_index"] == 2
    assert q13["id"] == 13
    assert q13["options"][3] == "Making models faster"
    assert q13["correct_index"] == 1


def test_parse_moodle_quiz_html_raises_when_no_questions_found():
    with pytest.raises(ValueError, match="No multiple-choice questions"):
        parse_moodle_quiz_html("<html><body><p>Not a quiz page</p></body></html>")


def test_import_course_lms_quiz_html_endpoint_preview_and_save(monkeypatch):
    monkeypatch.setattr(type(main_mod.db_manager), "postgres_url", property(lambda self: ""))
    main_mod.db_manager._course_quiz_history_memory.clear()
    monkeypatch.setattr(
        main_mod.db_manager,
        "resolve_course_canonical_name",
        lambda name: "1.7 Introduction to AI in Healthcare",
    )

    # 1. Dry-run preview (save=False) does not persist
    preview_req = main_mod.ImportLmsQuizHtmlRequest(
        html_content=SAMPLE_MOODLE_HTML,
        user_email="student@example.com",
        save=False,
        import_answers=True,
    )
    preview_res = main_mod.import_course_lms_quiz_html("1-7-introduction-to-ai-in-healthcare", preview_req)
    assert preview_res["saved"] is False
    assert preview_res["source"] == "original_lms"
    assert preview_res["question_count"] == 2
    assert len(main_mod.db_manager._course_quiz_history_memory) == 0

    # 2. Save (save=True) persists with Original LMS metadata projected in history
    save_req = main_mod.ImportLmsQuizHtmlRequest(
        html_content=SAMPLE_MOODLE_HTML,
        user_email="student@example.com",
        save=True,
        import_answers=True,
    )
    save_res = main_mod.import_course_lms_quiz_html("1-7-introduction-to-ai-in-healthcare", save_req)
    assert save_res["saved"] is True
    assert save_res["quiz_id"] == "lms_attempt_12025_cmid_3296"

    hist = main_mod.db_manager.get_course_quiz_history("1.7 Introduction to AI in Healthcare", user_email="student@example.com")
    assert len(hist) == 1
    assert hist[0]["quiz_title"] == "Quiz 1"
    assert hist[0]["source"] == "original_lms"
    assert hist[0]["is_original_lms"] is True
    assert hist[0]["source_label"] == "Original LMS"


def test_build_lms_style_blueprint_and_novelty_filter():
    parsed = parse_moodle_quiz_html(SAMPLE_MOODLE_HTML)
    blueprint = build_lms_style_blueprint([parsed["quiz_data"]])
    assert blueprint["reference_label"] == "Quiz 1"
    assert blueprint["total_reference_questions"] == 2
    assert blueprint["typical_option_count"] == 4
    assert "PROFESSOR EXAM STYLE BLUEPRINT" in blueprint["prompt_instructions"]
    assert "STRICT NOVELTY RULE" in blueprint["prompt_instructions"]

    generated = [
        {"id": 1, "question": "Which chatbot developed in the 1960s laid the foundation for modern conversational AI?", "options": ["A", "B", "C", "D"], "correct_index": 0},
        {"id": 2, "question": "Which deep learning architecture introduced skip connections for residual medical image classification?", "options": ["ResNet", "AlexNet", "KNN", "Apriori"], "correct_index": 0},
    ]
    filtered = filter_duplicate_lms_questions(generated, blueprint["reference_questions"])
    assert len(filtered) == 1
    assert "ResNet" in filtered[0]["options"]
