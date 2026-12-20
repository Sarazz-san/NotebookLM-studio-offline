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

NotebookLM peut aussi enregistrer le recto et le verso comme des blocs :

```json
{
  "title": "Cartes",
  "cards": [{
    "front": { "flashcardContentBlock": [{ "type": "text", "content": "Recto" }] },
    "back": { "flashcardContentBlock": [{ "type": "text", "content": "Verso" }] }
  }]
}
```

## Mind map

Arbre `{ "name": "Racine", "children": [ … ] }`.

## Autres types

- rapport : Markdown, tableaux, citations et images dont l’adresse est conservée
- tableau : CSV, en-tête fixe et filtre
- slides : PDF en scène de présentation, clavier et plein écran
- infographie et carte : image avec zoom et déplacement
- mind map : diagramme avec zoom libre, nœuds pliables un par un, tout plier et tout déplier
- quiz : une question à la fois, précédente et suivante même sans réponse, indice, vérification facultative, puis score
- flashcards : recto et verso distincts, mélange, cartes à revoir
- audio et vidéo : lecture avec vitesse
- fichier ou type sans lecteur dédié : le contenu est reconnu (PDF, image, texte, JSON) ou proposé au téléchargement
