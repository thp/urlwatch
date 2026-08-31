Deprecated Features
===================

As features are deprecated and cleaned up, they are documented
here with steps to update your configuration for replacements.

``treat_new_as_changed`` job option (since UNRELEASED)
------------------------------------------------------

Job option ``treat_new_as_changed`` is replaced by reporter option ``report_new``.


.. _aioxmpp-deprecated:

XMPP reporter (since UNRELEASED)
--------------------------------

The latest ``aioxmpp`` release is from 2023-02-05. It still requires an old ``lxml``
version (< 5.0.0), but those versions (tested with 4.9.4) are incompatible with
newer Python versions (>= 3.13) and ``urlwatch`` requires ``lxml >= 5.0.0`` now.

Among other things when building lxml from source, ``_PyInterpreterState_Get()`` was
`removed in Python 3.13 <https://github.com/python/cpython/pull/106321>`__
and old lxml versions still require it.

The XMPP reporter is currently still kept available for users who need it, but without
a replacement, the reporter is marked for removal in some future version (likely
once Python 3.12's security support ends on 2028-10-31, as then there will be no
supported Python version that still works with lxml < 5.0.0).

``aioxmpp`` is still `maintained at Codeberg <https://codeberg.org/jssfr/aioxmpp>`__,
but as its ``README`` says:

    Notice: As of January 14th, 2024, aioxmpp entered a new mode of operation,
    which hasn't been fully documented yet elsewhere. There will be no further
    releases, until there are more contributors who stick around and care for the
    maintenance and quality of the code. Maintaining it alone at the previous
    quality level is something I simply cannot deliver anymore.


``networkidle0`` and ``networkidle2`` for ``wait_until`` in browser jobs (since 2.28)
-------------------------------------------------------------------------------------

Since version 2.28, execution of browser jobs uses Playwright instead of pyppetteer.

The previously-supported ``wait_until`` values of ``networkidle0`` and ``networkidle2``
are not supported anymore. Playwright supports the values ``load``, ``domcontentloaded``,
``networkidle`` (discouraged) or ``commit`` instead.

Existing settings of ``networkidle0`` and ``networkidle2`` will be mapped to
``networkidle``, and a warning will be issued. To silence the warning and continue
to use ``networkidle``, specify ``wait_until: networkidle`` explicitly.


Filters without subfilters (since 2.22)
---------------------------------------

In older urlwatch versions, it was possible to write custom
filters that do not take a ``subfilter`` as argument.

If you have written your own filter code like this:

.. code:: python

   class CustomFilter(filters.FilterBase):
       """My old custom filter"""

       __kind__ = 'foo'

       def filter(self, data):
           ...

You have to update your filter to take an optional subfilter
argument (if the filter configuration does not have a subfilter
defined, the value of ``subfilter`` will be ``None``):

.. code:: python

   class CustomFilter(filters.FilterBase):
       """My new custom filter"""

       __kind__ = 'foo'

       def filter(self, data, subfilter):
           ...


string-based filter definitions (since 2.19)
--------------------------------------------

With urlwatch 2.19, string-based filter lists are deprecated,
because they are not as flexible as dict-based filter lists
and had some problems (e.g. ``:`` and ``,`` are treated in a
special way and cannot be used in subfilters easily).
If you have a filter definition like this:

.. code:: yaml

   filter: css:body,html2text:re,strip

You can get the same results with a filter definition like this:

.. code:: yaml

   filter:
     - css:
         selector: body
     - html2text:
         method: re
     - strip

Since ``selector`` is the default subfilter for ``css``, and ``method``
is the default subfilter for ``html2text``, this can also be written as:

.. code:: yaml

   filter:
     - css: body
     - html2text: re
     - strip

If you just have a single filter such as:

.. code:: yaml

   filter: html2text

You can change this filter to dict-based using:

.. code:: yaml

   filter:
     - html2text


keyring setting in SMTP reporter configuration (since 2.18)
-----------------------------------------------------------

Since version 2.18, the SMTP reporter configuration now uses ``auth``
to decide if SMTP authentication should be done or not. Previously,
this setting was called ``keyring``. If you have an old configuration
like this:

.. code:: yaml

   report:
     email:
       smtp:
         host: localhost
         keyring: false
         port: 25
         starttls: true
       subject: '{count} changes: {jobs}'

You can change the setting to this (replace ``keyring`` with ``auth``):

.. code:: yaml

   report:
     email:
       smtp:
         host: localhost
         auth: false
         port: 25
         starttls: true
       subject: '{count} changes: {jobs}'
