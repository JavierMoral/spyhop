{#- The fix turn of the implementation agent when checkpoints after the
    implementation fail. turn.md includes it and adds the end of the turn. -#}
Spyhop ha ejecutado los checkpoints y han fallado: {{ failed | join(", ") }}.
Lee CLAUDE-CHECKPOINTS.md y los informes {% for name in failed %}CLAUDE-CHECKPOINT-{{ name }}.md{{ ", " if not loop.last }}{% endfor %}.
Antes de cambiar código, comprueba en el código cada hallazgo high y medium, y dale una de estas clases. Si encajan varias, gana la primera:
1. Preexistente: el informe lo marca como pre-existing. No lo corrijas. Ponlo en «Visto pero no tocado» de CLAUDE-RESULT.md.
2. Contrato ambiguo: el hallazgo depende de una decisión que CLAUDE-TASK.md y CLAUDE-PLAN.md no toman.
3. Corregible: el hallazgo es correcto y está en el alcance del ticket. Corrígelo con un commit por corrección y vuelve a pasar los tests de los módulos que cambies.
4. Compromiso: el hallazgo es correcto, pero corregirlo cuesta más que aceptarlo, por ejemplo porque cambia una API pública o sale del alcance del ticket.
5. Incorrecto: el hallazgo no es correcto. No cambies el código. Escribe el motivo en CLAUDE-NOTE-<checkpoint>.md, con los comandos y la salida que lo prueban: Spyhop da esa nota al checkpoint en la ronda siguiente, y el checkpoint la comprueba. Borra la nota de un checkpoint cuando ya no sea correcta.
No aceptes ni rechaces un hallazgo solo por lo que dice el informe.
Corrige primero los hallazgos corregibles. Si queda un hallazgo de contrato ambiguo o de compromiso, termina el turno con status question: da cada hallazgo, las opciones y el coste de cada una.
En un hallazgo de mutation, corrige el test, no el código de producción.
Una corrección de seguridad lleva un título de commit neutro, que dice qué hace el cambio y nunca describe el problema; lo mismo vale para los comentarios y los nombres de test.
No edites CLAUDE-CHECKPOINTS.md ni los informes. No hagas push.
Después reescribe CLAUDE-RESULT.md, con una sección «Hallazgos» que da cada hallazgo con su checkpoint, su clase y lo que has hecho.
