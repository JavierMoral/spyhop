### Dependencias

Comprueba las dependencias antes de planificar. Una dependencia que aparece a
mitad de la implementación obliga a planificar de nuevo.

- **Bloqueos declarados.** Spyhop no arranca la run mientras el ticket tiene
  enlaces `is blocked by` o `depends on` a tickets que no están terminados. Si
  aparece un enlace de esos durante el trabajo, para. No escribas código.
  Anota los bloqueos en CLAUDE-PLAN.md.
- **Requisitos no declarados.** Busca en el código las clases que piden los
  criterios de aceptación. Si falta la base que tienen que extender y un subtask
  hermano abierto dice en su título que la crea, para. Escribe en CLAUDE-PLAN.md
  las tres opciones y recomienda una:
  - Apilar sobre el hermano: la rama sale de la rama del hermano y se entrega
    después de ella.
  - Seguir de forma independiente: la base se construye aquí y el solape se
    resuelve al integrar.
  - Parar: el hermano tiene que entrar antes.
- No absorbas nunca el trabajo de un subtask hermano para desbloquearte.

Para detenerte, termina el turno con status question y la pregunta «<KEY>:
bloqueado, ver CLAUDE-PLAN.md». Explica cada decisión completa en
CLAUDE-PLAN.md: qué es, el `path:line` del que depende, las opciones y tu
recomendación.
