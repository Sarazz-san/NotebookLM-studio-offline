# Hypothèses de formats

Les réponses réelles de `notebooklm-py` pour quiz, flashcards et mind maps ne
sont pas supposées ici. Les parseurs acceptent les formes courantes suivantes :

- quiz : tableau d’objets `{question|text, options, answer}` ;
- flashcards : tableau `{front|question, back|answer}` ;
- mind map : arbre `{name|title|label, children}`.

Un format inattendu produit une collection vide et l’interface doit afficher un
message explicite. Ces hypothèses seront remplacées après téléchargement d’un
artefact léger depuis l’interface.
