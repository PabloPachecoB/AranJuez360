## Qué cambia
<!-- En 2–3 líneas, para alguien que no estuvo en la conversación. -->

## Cómo se probó
- [ ] `python manage.py test` en verde
- [ ] `python manage.py makemigrations --check --dry-run` → "No changes detected"
- [ ] `npm run build` (si toqué la web)
- [ ] `e2e/` (si toqué flujos de usuario)
- [ ] Probado a mano en: <!-- celular / PC / caja -->

## Riesgos
- [ ] Tiene migraciones (¿cambian datos existentes?)
- [ ] Cambia la API que usa la app móvil
- [ ] Toca secretos, permisos o datos personales

Rama destino: `integracion-equipo` (o `master` solo para versiones y `hotfix/...`). Guía: `docs/FLUJO_DE_TRABAJO.md`.
