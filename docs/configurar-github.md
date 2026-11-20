# Configurar GitHub

Se hace una sola vez. Por ahora el repo es **privado y está en la cuenta personal de Toto**
(`Toto2980`).

## 1. Crear el repo

1. Entrar a <https://github.com/new>.
2. Owner: `Toto2980`. Nombre: `seguimiento-entregas`. Visibilidad: **Private**.
3. **No** marcar README, .gitignore ni licencia, porque el contenido ya está preparado.

## 2. Subir el contenido preparado

```bash
git clone seguimiento-entregas.bundle seguimiento-entregas
cd seguimiento-entregas
git remote set-url origin https://github.com/Toto2980/seguimiento-entregas.git
git push -u origin main
```

Después, en la pestaña *Actions*, esperar a que el CI corra una vez. Así GitHub aprende
los nombres de los checks.

## 3. Proteger `main`

**Restricción del plan:** si la cuenta es GitHub Free, GitHub no deja proteger ramas
ni usar rulesets en repos **privados**. Hay dos caminos:

### Opción A: GitHub Pro (US$ 4 por mes), recomendada si TT-01 tiene que cumplirse tal cual

*Settings → Branches → Add classic branch protection rule* para `main`:

- Require a pull request before merging (aprobaciones: 0 mientras haya un solo desarrollador).
- Require status checks to pass: `Lint y formato`, `Tests y cobertura del dominio`,
  `Migraciones contra base vacía`, `Escaneo de vulnerabilidades (RNF-21)`.
- Require branches to be up to date before merging.
- Do not allow bypassing the above settings (así también aplica al dueño).
- Bloquear los force pushes y el borrado de la rama.

Lo mismo por consola, con `gh` logueado:

```bash
gh api -X PUT repos/Toto2980/seguimiento-entregas/branches/main/protection \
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

### Opción B: seguir en Free, con la regla cumplida por costumbre

- Nunca hacer push directo a `main`: todo cambio entra por una rama y un PR.
- Mergear solo cuando los 4 checks del CI estén en verde.
- El CI corre igual en cada push. Lo único que no hay es un bloqueo que lo haga obligatorio.
- Opcional: un hook local que impide pushear a `main` desde tu compu:

  ```bash
  printf '#!/bin/sh\nwhile read l r rr rs; do [ "$rr" = refs/heads/main ] && { echo "No pushear a main: abrí un PR"; exit 1; }; done; exit 0\n' > .git/hooks/pre-push
  chmod +x .git/hooks/pre-push
  ```

## 4. Seguridad del repo

En *Settings → Code security*, activar **Dependabot alerts** y **Dependabot security updates**.
Si el plan lo permite, activar también **Secret scanning / Push protection**.

## Más adelante: pasar el repo a Casa Gourmet

El SRS pide que el código quede a nombre de la empresa (R-03, RNF-27). Cuando exista una
organización de Casa Gourmet, se usa *Settings → General → Danger Zone → Transfer ownership*.
La transferencia conserva el historial, los PRs y los issues, y GitHub redirige la URL vieja.
