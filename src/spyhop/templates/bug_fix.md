Corrección de un bug. El objetivo es corregir la causa, no el síntoma, con
pruebas que una persona pueda revisar:

- Reproduce el fallo por el camino del usuario del ticket antes de cambiar
  nada. Si no puedes, escribe en el plan qué falta y por qué tu camino se
  parece al del ticket.
- En CLAUDE-PLAN.md, da la causa raíz con su evidencia: debe explicar el
  fallo y también por qué un camino parecido no falla. Indica dónde va el
  test de regresión, que usa la reproducción del ticket.
- En CLAUDE-PLAN.md, sigue el dato desde donde se guarda hasta donde lo ve el
  usuario. Para cada capa del camino (caché, índice, exportación, API remota,
  otro renderizador), di si la corrección se ejecuta en ella. Una capa que
  entrega el dato sin pasar por la corrección es un riesgo «Limita el cambio».
- Añade un test que falle sin la corrección y pase con ella.
- Haz el cambio mínimo que corrige la causa.

{% include "debugging.md" %}
