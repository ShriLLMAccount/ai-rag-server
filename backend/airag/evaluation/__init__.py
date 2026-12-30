"""Evaluation: two questions that must not be mixed up.

* **Does the application do what it says?** (``apptest``, ``scenarios``, ``lab``) Fixed situations with scripted answers, a clock that the
  scenario controls and a new data directory for each. The result is the same every time, needs no model and says nothing about one.
* **How good are the answers of a model with this application?** (``quality``, ``datasets``, ``grading``) Questions with known answers, asked
  through the same chat as everything else. The result holds for one model, one configuration and one set of questions, and it varies.
"""
