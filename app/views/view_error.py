from app import app
from flask_login import current_user
from flask import jsonify, redirect, render_template, request
from werkzeug.exceptions import HTTPException

from app.views.view_api_v1 import ApiError, check_api_key, is_api_request

@app.errorhandler(Exception)
def redirect_error(e):
    app.logger.error("An error occurred at %s", request.url, exc_info=True)
    if is_api_request():
        try:
            check_api_key()
        except ApiError as api_error:
            return jsonify(api_error.body), api_error.status

        status = e.code if isinstance(e, HTTPException) else 500
        message = "Unknown API call." if status in (404, 405) else "Internal error."
        return jsonify({'error': message}), status

    return redirect('/error')

@app.route('/error')
def error():
    return render_template('view:error.html', USER=current_user)