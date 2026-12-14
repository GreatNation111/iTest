"""Student & Admin Analytics JSON APIs backed by PostgreSQL."""
from flask import Blueprint, g, jsonify
from app.auth.decorators import require_auth
from app.services.analytics_service import get_student_analytics

analytics_bp = Blueprint('analytics_bp', __name__, url_prefix='/api/analytics')


@analytics_bp.route('/me', methods=['GET'])
@require_auth(redirect_on_fail=False)
def my_analytics():
    data = get_student_analytics(g.current_user)
    return jsonify({
        'total_assessments': data['total_assessments'],
        'total_questions_attempted': data['total_questions_attempted'],
        'avg_score_pct': data['avg_score_pct'],
        'overall_accuracy_pct': data['overall_accuracy_pct'],
        'trend_delta': data['trend_delta'],
        'trend_series': data['trend_series'],
        'subject_stats': data['subject_stats'],
        'weak_areas': [
            {k: v for k, v in w.items() if k != 'keypoints_links'}
            for w in data['weak_areas']
        ],
        'difficulty_stats': data['difficulty_stats'],
        'recommendations': data['recommendations'],
        'thresholds': data['thresholds'],
    })
