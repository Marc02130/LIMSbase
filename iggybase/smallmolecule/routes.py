import os
from flask_security import login_required, current_user
from flask import abort, request, send_from_directory
from werkzeug.exceptions import NotFound
from iggybase.web_files.decorators import templated
from iggybase import core
from iggybase import g_helper
from iggybase.web_files.page_template import PageTemplate
from collections import OrderedDict
from .forms import LipidAnalysisForm
from .lipid_analysis import (LipidAnalysis, LipidAnalysisTooLarge, ZIP_FILE,
        new_run, run_path, remove_shared_run_files)
from . import smallmolecule
from config import Config

MODULE_NAME = 'smallmolecule'

smallmolecule.record_once(lambda state: remove_shared_run_files())


def _upload_size(upload):
    stream = upload.stream
    stream.seek(0, os.SEEK_END)
    size = stream.tell()
    stream.seek(0)
    return size


def _discard_run(saved, run_dir):
    for path in saved:
        if os.path.exists(path):
            os.remove(path)
    try:
        os.rmdir(run_dir)
    except OSError:
        pass

@smallmolecule.route('/')
@templated()
def default():
    pt = PageTemplate('smallmolecule', 'index')
    return pt.page_template_context()


@smallmolecule.route( '/qc/ajax' )
@login_required
def qc_ajax(facility_name):
    return core.routes.build_summary_ajax('qc', {('test_smms', 'status_id'):'pending'})


@smallmolecule.route( '/qc/' )
@login_required
@templated()
def qc(facility_name):
    oac = g_helper.get_org_access_control()
    test_status_pass = oac.get_select_list_item('test_smms', 'status_id', 'PASSED')
    sample_status_pass = oac.get_select_list_item('sample_smms', 'status_id', 'PASSED')
    # on pass update status and date_finished
    choose_action = OrderedDict({
        'Pass':'{"test_smms":{"status_id":' + str(getattr(test_status_pass,
            'id', None))
                + '},"sample_smms":{"status_id":' + str(getattr(sample_status_pass,'id', None))
                + ',"date_finished":"now"}}'})
    # on fail set test status to fail and sample status to in progress
    # must add fail second to maintain order in dict
    test_status_fail = oac.get_select_list_item('test_smms', 'status_id', 'FAILED')
    sample_status_pending = oac.get_select_list_item('sample_smms', 'status_id', 'IN PROGRESS')
    choose_action['Fail'] = ('{"test_smms":{"status_id":' + str(getattr(test_status_fail, 'id', None))
            + '},"sample_smms":{"status_id":' + str(getattr(sample_status_pending, 'id', None))
            + '}}')
    # TODO: would be better to get any field not just visible ones, cant get
    # test name
    hidden_fields = {'message_fields':'["sample_smms|name"]'}
    context = {'choose_action': choose_action, 'hidden_fields': hidden_fields}
    return core.routes.build_summary('qc', 'choose_action_summary', context)

@smallmolecule.route('/lipid_analysis/', methods=['GET', 'POST'])
@login_required
@templated()
def lipid_analysis(facility_name):
    form_data = request.form
    form = LipidAnalysisForm()
    run_id = None
    debug = 'debug' in request.args
    if form.validate_on_submit():
        # Measure every upload before creating the run directory. An over-limit
        # file is refused with 413 and nothing is written.
        file1 = request.files[form.file1.name]
        file2 = request.files.get(form.file2.name)
        uploads = [file1]
        if file2 and file2.filename:
            uploads.append(file2)
        for upload in uploads:
            if _upload_size(upload) > Config.LIPID_MAX_UPLOAD_BYTES:
                abort(413)

        run_id, run_dir = new_run(current_user.id)
        file1_path = os.path.join(run_dir, 'file1.txt')
        file1.save(file1_path)
        saved = [file1_path]
        file2_path = None
        if file2 and file2.filename:
            file2_path = os.path.join(run_dir, 'file2.txt')
            file2.save(file2_path)
            saved.append(file2_path)

        try:
            la = LipidAnalysis([file1_path, file2_path], run_dir)
            la.filter_rows(form.data['retention_time_filter'],
                    form.data['group_pq_filter'],
                    form.data['group_sn_filter'],
                    form.data['group_area_filter'],
                    form.data['group_height_filter']
            )
            la.subtract_blank(form.data['blank'], form.data['mult_factor'])
            la.remove_columns(form.data['remove_cols'])
            la.normalize(form.data)
            subclass_stats, class_stats = la.calc_class_stats(form.data['class_stats'])
            la.write_results()
        except LipidAnalysisTooLarge:
            _discard_run(saved, run_dir)
            abort(413)

    context = {'params': {}}
    if debug:
        context['params'] = {'debug': True}
    pt = PageTemplate(MODULE_NAME, 'lipid_analysis', getattr(context, 'page_context', None))
    return pt.page_template_context(form=form, run_id=run_id, **context)


@smallmolecule.route('/lipid_analysis/<run_id>/' + ZIP_FILE)
@login_required
def lipid_analysis_download(facility_name, run_id):
    # Only the caller's own runs directory is ever opened. A direct 404 skips
    # the metadata error page.
    path = run_path(current_user.id, run_id)
    if path is None:
        return '', 404
    try:
        return send_from_directory(path, ZIP_FILE, as_attachment=True)
    except NotFound:
        return '', 404
