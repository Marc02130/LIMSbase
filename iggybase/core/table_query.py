from flask import request, g
import time
from collections import OrderedDict
from markupsafe import Markup, escape
from iggybase import utilities as util
from iggybase import g_helper
from .field_collection import FieldCollection


def html_anchor(href, text, new_tab=False):
    """Anchor whose URL and visible text are escaped first.

    Summary cells and the save message are later marked safe. Escaping has to
    happen before that, or a stored value such as <script> is a live element.
    """
    if new_tab:
        pattern = '<a href="{href}" target="_blank">{text}</a>'
    else:
        pattern = '<a href="{href}">{text}</a>'
    return Markup(pattern).format(href=escape(href), text=escape(text))


def escape_cell(value):
    """Escape a stored text cell once; anchors are already Markup.

    The summary grid writes each JSON cell with innerHTML, and the detail and
    child tables render cells as HTML. Numbers, dates, and None are left as
    they are so the JSON types do not change.
    """
    if isinstance(value, str):
        return escape(value)
    return value

# Retreives and formats data based on table_query
class TableQuery:
    def __init__ (self, id, order, display_name, table_name = None, criteria = {}, description = ''):
        self.id = id
        self.order = order
        self.display_name = (display_name or table_name).replace('_', ' ')
        self.table_name = table_name
        self.table_dict = OrderedDict() # results indexed by row id and table|field name
        self.criteria = criteria
        self.description = description
        self.rac = g_helper.get_role_access_control()
        # fields will be decided with id or table_name
        self.fc = FieldCollection(id, table_name)

    def get_results(self, allow_links):
        """ calls several class functions and returns results
        """
        start = time.time()
        # TODO: set_fk_fields is slow
        self.fc.set_fk_fields()
        current = time.time()
        print('set fk: ' + str(current - start))
        results = []
        self.criteria = self.add_table_query_criteria(self.criteria)
        current = time.time()
        print('crit: ' + str(current - start))
        self.oac = g_helper.get_org_access_control()
        current = time.time()
        print('before table query data: ' + str(current - start))
        self.results = self.oac.get_table_query_data(
                self.fc,
                self.criteria,
                allow_links
        )
        return self.results

    def add_table_query_criteria(self, orig_criteria):
        criteria = {}
        # add criteria from get params
        filters = util.get_filters()
        for key, val in filters.items():
            field = self.fc.fields.get(key)
            if field is None or not self.request_filterable(field):
                continue
            criteria_key = (field.TableObject.name, field.Field.display_name)
            criteria[criteria_key] = val
        # A summary opened by table name has no table_query id and no saved
        # criteria. Skip that query; its joins are unused on this path.
        if self.id:
            res = self.rac.table_query_criteria(
                self.id
            )
            for row in res:
                criteria_key = (row.TableObject.name, row.Field.display_name)
                if row.TableQueryCriteria.comparator != None:
                    criteria[criteria_key] = {
                            'compare': row.TableQueryCriteria.comparator,
                            'value': row.TableQueryCriteria.value
                    }
                else:
                    criteria[criteria_key] = row.TableQueryCriteria.value
        criteria.update(orig_criteria)
        return criteria

    @staticmethod
    def request_filterable(field):
        """Whether a request parameter may filter rows on this field.

        Which rows come back shows whether a guess matched, so a caller may
        only filter on a value the summary shows them. A calculation's
        criterion applies to the raw underlying column, which can be a hidden
        field of the same query, so calculations are never filtered on.
        """
        if field.is_foreign_key and field.FK_Field is not None:
            compared = field.FK_Field.display_name
        else:
            compared = field.Field.display_name
        return (field.visible
                and not field.is_calculation()
                and field.Field.display_name not in util.CREDENTIAL_COLUMNS
                and compared not in util.CREDENTIAL_COLUMNS)

    def format_results(self, add_row_id = True, allow_links = True):
        """Formats data
        loops through rows if
        - allow_links, the results are HTML: every text cell is escaped
        - calculates calculated fields
        - file fields which need to be made into links
        - linked fields, which are escaped here rather than in the SQL select
        TODO: there might be a bug to fix here since invisible fields that might
        be in calculations will not be in the select from get_table_query_data
        """
        if self.results:
            # Row.keys() was removed in SQLAlchemy 2.1. _fields is the
            # ordered list of column labels.
            keys = list(self.results[0]._fields)
        # keep track of special fields
        calc_fields = []
        file_fields = []
        link_fields = []
        invisible_fields = []
        url_root = request.url_root
        for field in self.fc.fields.values():
            if field.is_calculation():
                calc_fields.append(field.name)
            if not field.visible:
                invisible_fields.append(field.name)
            if field.type == 'file':
                file_fields.append(field.name)
            elif field.link_visible():
                link_fields.append(field.name)
        # A download sets allow_links false. Those cells stay raw: no anchor
        # and no HTML escaping, which would corrupt the CSV.
        if allow_links or calc_fields or file_fields or link_fields:
            row_list = []
            for row in self.results:
                row_formatted = []
                for i, col in enumerate(row):
                    name = keys[i]
                    if name in invisible_fields:
                        continue
                    elif name in calc_fields:
                            col = self.fc.fields[name].calculate(col, row,
                                    keys)
                    elif allow_links and name in file_fields and col != None:
                        filelist = col.split('|')
                        file_links = []
                        row_name = None
                        for file in filelist:
                            if not row_name:
                                # row_name is being selected like:
                                # rowname/one,two,three
                                # it will only show up in the split of the first
                                # file but should be used for all
                                file_split = file.split('/')
                                if len(file_split) > 1:
                                    row_name = file_split[0]
                                    file = ('/').join(file_split[1:])
                            link = self.fc.fields[name].get_file_link(url_root, row_name, file)
                            file_links.append(html_anchor(link, file, new_tab=True))
                        col = Markup('|').join(file_links)
                    elif allow_links and name in link_fields and col != None:
                        prefix = self.fc.fields[name].get_link('detail')
                        col = html_anchor(prefix + str(col), col)
                    if allow_links:
                        col = escape_cell(col)
                    row_formatted.append(col)
                if row_formatted:
                    row_list.append(row_formatted)
            self.results = row_list
        return self.results

    def get_first_row_dict(self):
        row_dict = OrderedDict()
        row = self.get_first()
        # using index because formatted results are list and unformatted results
        # are a sqlalchemy object and both contian only visible fields and need
        # to pull the display name from fields dict
        i = 0
        for key, field in self.fc.fields.items():
            if field.visible:
                row_dict[field.display_name] = row[i]
                i += 1 # only visible values will be in results
        return row_dict

    def get_first(self): # for detail
        return self.results[0]

    def update_message(self, rows, message_fields):
        """Escaped labels for updated rows, from the unformatted results.

        The page inserts these with jQuery html().
        """
        updated_info = []
        for row in rows:
            mapping = row._mapping
            row_fields = []
            for field in message_fields:
                val = mapping[field] if field in mapping else None
                if val:
                    row_fields.append(str(escape(val)))
            if row_fields:
                label = ', '.join(row_fields)
            else:
                label = str(escape('no ' + ', '.join(message_fields)
                        + ' for id = ' + mapping['DT_RowId']))
            if label not in updated_info:
                updated_info.append(label)
        return updated_info

    def get_display_name(self, name):
        # get field obj display name from table_name|field_name
        return self.fc.fields[name].display_name
