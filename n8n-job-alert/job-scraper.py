from flask import Flask, jsonify, request
import requests
import logging

app = Flask(__name__)
logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)

RAPIDAPI_KEY = 'YOUR_RAPIDAPI_KEY_HERE'


def search_google_jobs(keyword, location='India', count=15):
    """Google Jobs via RapidAPI JSearch"""
    url = "https://jsearch.p.rapidapi.com/search"

    query = f"{keyword} in {location}" if location else keyword

    params = {
        'query': query,
        'page': 1,
        'num_pages': 1,
        'country': 'in',
        'date_posted': 'week',
    }

    headers = {
        'x-rapidapi-host': 'jsearch.p.rapidapi.com',
        'x-rapidapi-key': RAPIDAPI_KEY,
    }

    try:
        resp = requests.get(url, headers=headers, params=params, timeout=20)
        resp.raise_for_status()
        data = resp.json()

        jobs = []
        for job in data.get('data', [])[:count]:
            apply_links = job.get('apply_options', [])
            apply_url = apply_links[0].get('apply_link', '') if apply_links else job.get('job_apply_link', '')

            salary_min = job.get('job_min_salary') or ''
            salary_max = job.get('job_max_salary') or ''
            salary_currency = job.get('job_salary_currency', '')
            if salary_min and salary_max:
                salary = f"{salary_currency} {salary_min} - {salary_max}"
            elif salary_min:
                salary = f"{salary_currency} {salary_min}+"
            else:
                salary = 'Not Disclosed'

            exp_required = job.get('job_required_experience', {}) or {}
            exp_min = exp_required.get('required_experience_in_months')
            if exp_min:
                exp_years = round(int(exp_min) / 12)
                exp_text = f"{exp_years}+ years"
            else:
                no_exp = exp_required.get('no_experience_required', False)
                exp_text = 'Fresher OK' if no_exp else 'See listing'

            skills = job.get('job_required_skills') or []
            if not skills:
                highlights = job.get('job_highlights', {}) or {}
                qualifications = highlights.get('Qualifications', [])
                skills = qualifications[:4] if qualifications else []

            description = job.get('job_description', '') or ''
            short_desc = description[:250].replace('\n', ' ').strip()

            jobs.append({
                'title': job.get('job_title', 'N/A'),
                'company': job.get('employer_name', 'N/A'),
                'experience': exp_text,
                'salary': salary,
                'location': job.get('job_city', '') or job.get('job_country', 'India'),
                'job_type': job.get('job_employment_type', 'N/A'),
                'skills': skills[:6] if isinstance(skills, list) else [],
                'posted': job.get('job_posted_at_datetime_utc', 'N/A')[:10] if job.get('job_posted_at_datetime_utc') else 'N/A',
                'description': short_desc,
                'apply_url': apply_url,
                'source': job.get('job_publisher', 'Google Jobs'),
                'company_logo': job.get('employer_logo', ''),
            })

        return {
            'keyword': keyword,
            'location': location,
            'total_found': data.get('status', '') and len(data.get('data', [])),
            'jobs_returned': len(jobs),
            'source': 'Google Jobs (via JSearch)',
            'jobs': jobs
        }

    except Exception as e:
        logger.error(f"JSearch failed: {e}")
        return {
            'keyword': keyword,
            'location': location,
            'error': str(e),
            'total_found': 0,
            'jobs_returned': 0,
            'jobs': []
        }


@app.route('/api/jobs')
def get_jobs():
    keyword = request.args.get('keyword', 'DevOps Engineer')
    location = request.args.get('location', 'India')
    count = int(request.args.get('count', 15))

    logger.info(f"Searching Google Jobs: {keyword} in {location}, count={count}")
    result = search_google_jobs(keyword, location, count)
    logger.info(f"Found {result['jobs_returned']} jobs")

    return jsonify(result)


@app.route('/health')
def health():
    return jsonify({'status': 'healthy'})


if __name__ == '__main__':
    logger.info("Starting Job Search API (Google Jobs) on port 5000...")
    app.run(host='0.0.0.0', port=5000)
