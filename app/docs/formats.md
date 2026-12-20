# Formats lus par Studio Offline

Les téléchargements JSON viennent de `notebooklm-py`. L’interface accepte ces formes réelles et les formes tableau plus simples.

## Quiz

```json
{
  "title": "Quiz",
  "questions": [
    {
      "question": "Capitale de la France ?",
      "answerOptions": [
        { "text": "Paris", "isCorrect": true },
        { "text": "Lyon", "isCorrect": false }
      ],
      "hint": "Île-de-France"
    }
  ]
}
```

Une liste `[{ "question": "…", "options": ["…"], "answer": "…" }]` reste acceptée.

## Flashcards

```json
{
  "title": "Cartes",
  "cards": [{ "front": "Recto", "back": "Verso" }]
}
```

## Mind map

Arbre `{ "name": "Racine", "children": [ … ] }`.

## Autres types

- rapport : Markdown
- tableau : CSV
- slides : PDF, toutes les pages
- infographie : image
- audio et vidéo : lecteurs natifs
