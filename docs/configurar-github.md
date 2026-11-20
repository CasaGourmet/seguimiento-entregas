# Configurar GitHub (TT-01)

Pasos manuales para crear la organización y dejar `main` protegida. Se hacen una sola vez.

## 1. Organización (lo hace Fede, o Toto y después la transfiere)

1. Entrar a <https://github.com/organizations/plan> y elegir el plan **Free**.
2. Nombre sugerido: `casa-gourmet` (o el que esté libre). Email de contacto: uno de la empresa.
3. "This organization belongs to: **A business or institution**", nombre: Casa Gourmet.
4. Fede queda como **Owner**. Invitar a Toto (`Toto2980`) desde *People → Invite member* con rol **Owner**
   (en GitHub Free no hay rol "admin" de organización separado: Owner es el que administra).
   Si se quiere que Toto tenga menos poder, invitarlo como **Member** y darle **Admin** solo en el repo.
5. Activar *Settings → Authentication security → Require two-factor authentication*.

## 2. Repositorio

1. *New repository* dentro de la organización: nombre `seguimiento-entregas`, **Private**,
   **sin** README, .gitignore ni licencia (el contenido ya está preparado).
2. Subir el contenido preparado:

   ```bash
   git clone seguimiento-entregas.bundle seguimiento-entregas
   cd seguimiento-entregas
   git remote set-url origin https://github.com/<organizacion>/seguimiento-entregas.git
   git push -u origin main
   ```

3. Esperar a que el CI corra una vez en *Actions* (así GitHub conoce los nombres de los checks).

## 3. Proteger `main`

*Settings → Branches → Add branch ruleset* (o *Add classic branch protection rule*) para `main`:

- Require a pull request before merging (aprobaciones: 0 mientras haya un solo desarrollador; 1 cuando sean dos).
- Require status checks to pass: `Lint y formato`, `Tests y cobertura del dominio`,
  `Migraciones contra base vacía`, `Escaneo de vulnerabilidades (RNF-21)`.
- Require branches to be up to date before merging.
- Block force pushes y deletions.

> Ojo: en repos **privados** con plan Free, GitHub no deja proteger ramas. Hace falta
> **GitHub Team** (US$ 4 por usuario por mes) o dejar el repo público, que no corresponde acá.
> Ver la sección "Costo" más abajo.

Alternativa por consola (con `gh` logueado como Owner):

```bash
gh api -X PUT repos/<organizacion>/seguimiento-entregas/branches/main/protection \
  --input - <<'JSON'
{
  "required_status_checks": {
    "strict": true,
    "contexts": [
      "Lint y formato",
      "Tests y cobertura del dominio",
      "Migraciones contra base vacía",
      "Escaneo de vulnerabilidades (RNF-21)"
    ]
  },
  "enforce_admins": true,
  "required_pull_request_reviews": { "required_approving_review_count": 0 },
  "restrictions": null,
  "allow_force_pushes": false,
  "allow_deletions": false
}
JSON
```

## 4. Seguridad del repo

*Settings → Code security*: activar **Dependabot alerts**, **Dependabot security updates** y
**Secret scanning / Push protection** si el plan lo permite.

## Costo

- Organización Free + repo privado: US$ 0, pero **sin** protección de rama.
- GitHub Team: US$ 4 por usuario por mes (con Toto y Fede, US$ 8). Incluye protección de rama
  y 3.000 minutos de Actions por mes para repos privados (el Free trae 2.000, alcanza de sobra).
- El tope de RNF-35 (US$ 10 por mes) es para hosting + base + dominio; GitHub queda aparte,
  pero conviene que los dueños lo sepan.
