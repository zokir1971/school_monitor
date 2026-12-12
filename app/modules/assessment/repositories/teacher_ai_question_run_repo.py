"""SQL operations for durable web requests; transactions belong to services."""
from sqlalchemy import text

HISTORY_SQL = r"""
WITH scoped AS (
    SELECT r.token, r.status, r.created_at, r.updated_at, r.proposal, r.item_id, r.item_ids,
           q.subject_id AS item_subject_id, q.grade_level AS item_grade,
           q.quarter AS item_quarter, q.language AS item_language, q.title AS item_title
    FROM teacher_ai_question_runs r
    LEFT JOIN question_bank_items q ON q.id=r.item_id AND q.created_by_user_id=:user_id
    WHERE r.user_id=:user_id AND r.status IN ('running','failed','completed')
), shaped AS (
    SELECT scoped.*,
      CASE WHEN jsonb_typeof(proposal->'raw'->'questions')='array' THEN
        CASE WHEN jsonb_array_length(proposal->'raw'->'questions') BETWEEN 1 AND 10
             THEN jsonb_array_length(proposal->'raw'->'questions') ELSE 0 END
      ELSE 0 END AS proposal_count,
      CASE WHEN jsonb_typeof(item_ids)='array' THEN LEAST(jsonb_array_length(item_ids),10)
           WHEN item_id IS NOT NULL THEN 1 ELSE 0 END AS item_count
    FROM scoped
), progress AS (
    SELECT shaped.*, COALESCE(receipts.saved_count,0)::int AS recovery_saved,
           receipts.first_unsaved
    FROM shaped
    LEFT JOIN LATERAL (
      SELECT count(*) FILTER (WHERE valid)::int AS saved_count,
             min(i) FILTER (WHERE NOT valid) AS first_unsaved
      FROM (
        SELECT i, CASE
          WHEN left(shaped.proposal->'saved'->>i::text,64) ~ '^[1-9][0-9]{0,9}$'
          THEN (left(shaped.proposal->'saved'->>i::text,64))::bigint <= 2147483647
          ELSE false END AS valid
        FROM generate_series(0,shaped.proposal_count-1) AS slots(i)
      ) slot_states
    ) receipts ON true
)
SELECT progress.token, progress.status, progress.created_at, progress.updated_at,
       (status='failed' AND proposal_count>0) AS can_recover,
       CASE WHEN status='failed' AND proposal_count>0 THEN proposal_count
            WHEN status='completed' THEN item_count ELSE 0 END AS total_count,
       CASE WHEN status='failed' AND proposal_count>0 THEN recovery_saved
            WHEN status='completed' THEN item_count ELSE 0 END AS saved_count,
       first_unsaved,
       left(COALESCE(proposal->'input'->>'grade_level',item_grade::text),8) AS grade_level,
       left(COALESCE(proposal->'input'->>'quarter',item_quarter::text),8) AS quarter,
       left(COALESCE(proposal->'input'->>'language',item_language::text),8) AS language,
       left(COALESCE(
         CASE WHEN jsonb_typeof(proposal->'raw'->'questions'->0->'title')='string'
              THEN proposal->'raw'->'questions'->0->>'title' ELSE NULL END,
         proposal->'raw'->'questions'->0->'title'->>'source',
         proposal->'input'->>'title',item_title,''),240) AS title,
       subjects.name_kz AS subject_name_kz, subjects.name_ru AS subject_name_ru
FROM progress
LEFT JOIN subjects ON subjects.id::text=COALESCE(proposal->'input'->>'subject_id',item_subject_id::text)
WHERE (:only_unfinished IS FALSE OR
       (status='running' OR (status='failed' AND proposal_count>0 AND recovery_saved<proposal_count)))
ORDER BY progress.created_at DESC, progress.token DESC
LIMIT :limit OFFSET :offset
"""



class TeacherAIQuestionRunRepo:
    @staticmethod
    async def create(db, *, token, user_id):
        await db.execute(text('INSERT INTO teacher_ai_question_runs(token,user_id) VALUES (:token,:user_id)'),
                         {'token': token, 'user_id': user_id})

    @staticmethod
    async def get(db, *, token, user_id, lock=False):
        sql = 'SELECT r.*, q.status AS item_status, q.language AS item_language, q.requires_bilingual AS item_requires_bilingual FROM teacher_ai_question_runs r LEFT JOIN question_bank_items q ON ' \
              'q.id=r.item_id WHERE r.token=:token AND r.user_id=:user_id'
        if lock:
            sql += ' FOR UPDATE OF r'
        result = await db.execute(text(sql), {'token': token, 'user_id': user_id})
        row = result.mappings().one_or_none()
        return dict(row) if row is not None else None

    @staticmethod
    async def claim(db, *, token, user_id, fingerprint):
        await db.execute(text(
            "UPDATE teacher_ai_question_runs SET status='running',fingerprint=:fingerprint,updated_at=now() WHERE "
            "token=:token AND user_id=:user_id AND status='pending'"),
                         {'token': token, 'user_id': user_id, 'fingerprint': fingerprint})

    @staticmethod
    async def complete(db, *, token, user_id, item_id, warnings, item_ids=None):
        import json
        await db.execute(text(
            "UPDATE teacher_ai_question_runs SET status='completed',item_id=:item_id,item_ids=CAST(:item_ids AS jsonb),warnings=CAST(:warnings AS "
            "jsonb),updated_at=now() WHERE token=:token AND user_id=:user_id AND status='running'"),
                         {'token': token, 'user_id': user_id, 'item_id': item_id,
                          'item_ids': json.dumps(item_ids or [item_id]),
                          'warnings': json.dumps(list(warnings), ensure_ascii=False)})

    @staticmethod
    async def fail(db, *, token, user_id, error_code):
        await db.execute(text(
            "UPDATE teacher_ai_question_runs SET status='failed',error_code=:error_code,updated_at=now() WHERE "
            "token=:token AND user_id=:user_id AND status='running'"),
                         {'token': token, 'user_id': user_id, 'error_code': error_code[:100]})

    @staticmethod
    async def save_proposal(db, *, token, user_id, proposal):
        import json
        await db.execute(text(
            "UPDATE teacher_ai_question_runs SET proposal=CAST(:proposal AS jsonb),updated_at=now() "
            "WHERE token=:token AND user_id=:user_id AND status IN ('running','failed')"),
            {'token':token, 'user_id':user_id, 'proposal':json.dumps(proposal,ensure_ascii=False)})


    @staticmethod
    async def history(db, *, user_id, only_unfinished, limit, offset):
        """One owner-scoped metadata query; no response bodies or answer keys."""
        result = await db.execute(text(HISTORY_SQL), dict(user_id=user_id,
            only_unfinished=only_unfinished, limit=limit, offset=offset))
        return [dict(row) for row in result.mappings().all()]
