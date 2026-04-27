"""
layer3_skills/adports/dotnet_cqrs_adports_skills.py

AD Ports .NET CQRS scaffolding — ONE public skill, all helpers internal.

Public skill  (appears in Skill Store + Registry):
  scaffold_dotnet_cqrs_service  — writes a full .NET 9 CQRS solution to disk

Internal helper functions (plain Python, NOT @skill decorated, never appear in store):
  _generate_solution_files        — .sln + all .csproj files
  _generate_domain_layer          — BaseEntity, Entities, Interfaces, Exceptions
  _generate_application_layer     — Commands, Queries, Handlers, Validators, DTOs
  _generate_infrastructure_layer  — DbContext, Repositories, Keycloak wiring
  _generate_api_layer             — Controllers, Program.cs, Middleware, appsettings
  _generate_tests                 — xUnit Unit + Integration tests
  _generate_devops_files          — Dockerfile, docker-compose, GitLab CI, .gitignore
"""
from __future__ import annotations
import os
import sys
import json
import hashlib
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "../../.."))
from src.layer3_skills.registry import skill


# ══════════════════════════════════════════════════════════════════════════════
# PUBLIC SKILL — the ONLY entry that appears in the Skill Store + Registry
# ══════════════════════════════════════════════════════════════════════════════

@skill(
    name="scaffold_dotnet_cqrs_service",
    description=(
        "Scaffold a complete .NET 9 CQRS microservice following AD Ports standards "
        "(MediatR, EF Core + PostgreSQL, Keycloak JWT, OpenTelemetry, FluentValidation, "
        "xUnit tests, Dockerfile, GitLab CI). Writes all files to output_dir on disk."
    ),
    category="developer-tools",
    icon="🏗️",
)
async def scaffold_dotnet_cqrs_service(
    service_name: str,
    namespace: str,
    output_dir: str,
    entities: str = "Item",
    database: str = "postgres",
) -> str:
    """
    Parameters
    ----------
    service_name : Display name, e.g. "DangerousGoodsDeclaration"
    namespace    : Root C# namespace, e.g. "AdPorts.Cargo.DGD"
    output_dir   : Absolute path where all files are written, e.g. "C:/Projects/DGD"
    entities     : Comma-separated domain entity names, e.g. "Declaration,Consignment"
    database     : "postgres" (default) | "sqlserver" | "sqlite"
    """
    entity_list = [e.strip() for e in entities.split(",") if e.strip()] or ["Item"]

    # Collect all generated file content
    all_files: dict[str, str] = {}
    all_files.update(_generate_solution_files(service_name, namespace, entity_list, database))
    all_files.update(_generate_domain_layer(namespace, entity_list))
    all_files.update(_generate_application_layer(namespace, entity_list))
    all_files.update(_generate_infrastructure_layer(namespace, entity_list, database))
    all_files.update(_generate_api_layer(namespace, entity_list))
    all_files.update(_generate_tests(namespace, entity_list))
    all_files.update(_generate_devops_files(service_name, namespace))

    # ── Dry-run mode: return file tree as JSON (used by remote/download flows) ──
    # When output_dir is empty the caller wants content, not disk writes.
    if not output_dir or output_dir.strip() in ("", ".", "REMOTE", "DOWNLOAD"):
        return json.dumps({
            "mode": "dry_run",
            "service_name": service_name,
            "namespace": namespace,
            "entities": entity_list,
            "database": database,
            "file_count": len(all_files),
            "files": all_files,   # {relative_path: content}
        }, ensure_ascii=False)

    # ── Write to disk (local server mode) ────────────────────────────────────
    root = os.path.abspath(output_dir)
    written: list[str] = []
    errors:  list[str] = []

    for rel_path, content in all_files.items():
        full = os.path.join(root, rel_path.lstrip("/\\"))
        try:
            os.makedirs(os.path.dirname(full), exist_ok=True)
            with open(full, "w", encoding="utf-8") as f:
                f.write(content)
            written.append(rel_path)
        except Exception as exc:
            errors.append(f"{rel_path}: {exc}")

    # Build summary
    layer_counts = {
        "Solution":       sum(1 for p in written if p.endswith((".sln", ".csproj", "global.json", ".editorconfig"))),
        "Domain":         sum(1 for p in written if "/Domain/" in p),
        "Application":    sum(1 for p in written if "/Application/" in p),
        "Infrastructure": sum(1 for p in written if "/Infrastructure/" in p),
        "API":            sum(1 for p in written if "/Api/" in p),
        "Tests":          sum(1 for p in written if "/Tests/" in p),
        "DevOps":         sum(1 for p in written if any(k in p for k in ("Dockerfile", "docker-compose", ".gitlab-ci", ".gitignore", "README"))),
    }

    lines = [
        f"=== AD Ports .NET CQRS Scaffold: {service_name} ===",
        "",
        f"Root:      {root}",
        f"Namespace: {namespace}",
        f"Entities:  {', '.join(entity_list)}",
        f"Database:  {database}",
        "",
        f"Files written: {len(written)}  |  Errors: {len(errors)}",
        "",
    ]
    for layer, count in layer_counts.items():
        if count:
            lines.append(f"  {layer:<16} {count} file(s)")

    if errors:
        lines += ["", f"Errors ({len(errors)}):"] + [f"  ✗ {e}" for e in errors]

    lines += [
        "",
        "Next steps:",
        f'  cd "{root}"',
        f"  dotnet restore",
        f"  dotnet ef migrations add InitialCreate \\",
        f"    --project src/{namespace}.Infrastructure \\",
        f"    --startup-project src/{namespace}.Api",
        f"  dotnet run --project src/{namespace}.Api",
        f"  # Swagger → http://localhost:5000/swagger",
    ]
    return "\n".join(lines)


# ══════════════════════════════════════════════════════════════════════════════
# INTERNAL HELPERS — plain Python functions, NOT @skill decorated
# They are called only by scaffold_dotnet_cqrs_service above and never appear
# in the Skill Store or Registry.
# ══════════════════════════════════════════════════════════════════════════════

def _guid(seed: str) -> str:
    h = hashlib.md5(seed.encode()).hexdigest()
    return f"{h[:8]}-{h[8:12]}-{h[12:16]}-{h[16:20]}-{h[20:32]}".upper()


def _generate_solution_files(service_name: str, ns: str, entities: list[str], database: str) -> dict[str, str]:
    """Returns .sln, all .csproj, global.json, .editorconfig."""
    ef_pkg = {
        "postgres":  "Npgsql.EntityFrameworkCore.PostgreSQL",
        "sqlserver": "Microsoft.EntityFrameworkCore.SqlServer",
        "sqlite":    "Microsoft.EntityFrameworkCore.Sqlite",
    }.get(database.lower(), "Npgsql.EntityFrameworkCore.PostgreSQL")

    projects = [
        f"src/{ns}.Domain/{ns}.Domain.csproj",
        f"src/{ns}.Application/{ns}.Application.csproj",
        f"src/{ns}.Infrastructure/{ns}.Infrastructure.csproj",
        f"src/{ns}.Api/{ns}.Api.csproj",
        f"tests/{ns}.Tests/{ns}.Tests.csproj",
    ]
    sln_entries = "\n".join(
        f'Project("{{FAE04EC0-301F-11D3-BF4B-00C04F79EFBC}}") = '
        f'"{p.split("/")[-1].replace(".csproj","")}", "{p}", "{{{_guid(p)}}}"\nEndProject'
        for p in projects
    )

    files: dict[str, str] = {}
    files[f"{service_name}.sln"] = f"\nMicrosoft Visual Studio Solution File, Format Version 12.00\n{sln_entries}\n"

    files[f"src/{ns}.Domain/{ns}.Domain.csproj"] = f"""<Project Sdk="Microsoft.NET.Sdk">
  <PropertyGroup>
    <TargetFramework>net9.0</TargetFramework>
    <Nullable>enable</Nullable>
    <ImplicitUsings>enable</ImplicitUsings>
    <TreatWarningsAsErrors>true</TreatWarningsAsErrors>
  </PropertyGroup>
</Project>
"""
    files[f"src/{ns}.Application/{ns}.Application.csproj"] = f"""<Project Sdk="Microsoft.NET.Sdk">
  <PropertyGroup>
    <TargetFramework>net9.0</TargetFramework>
    <Nullable>enable</Nullable>
    <ImplicitUsings>enable</ImplicitUsings>
  </PropertyGroup>
  <ItemGroup>
    <ProjectReference Include="../{ns}.Domain/{ns}.Domain.csproj" />
  </ItemGroup>
  <ItemGroup>
    <PackageReference Include="MediatR" Version="12.*" />
    <PackageReference Include="FluentValidation.DependencyInjectionExtensions" Version="11.*" />
    <PackageReference Include="AutoMapper" Version="13.*" />
  </ItemGroup>
</Project>
"""
    files[f"src/{ns}.Infrastructure/{ns}.Infrastructure.csproj"] = f"""<Project Sdk="Microsoft.NET.Sdk">
  <PropertyGroup>
    <TargetFramework>net9.0</TargetFramework>
    <Nullable>enable</Nullable>
    <ImplicitUsings>enable</ImplicitUsings>
  </PropertyGroup>
  <ItemGroup>
    <ProjectReference Include="../{ns}.Domain/{ns}.Domain.csproj" />
    <ProjectReference Include="../{ns}.Application/{ns}.Application.csproj" />
  </ItemGroup>
  <ItemGroup>
    <PackageReference Include="{ef_pkg}" Version="9.*" />
    <PackageReference Include="Microsoft.EntityFrameworkCore.Tools" Version="9.*" />
    <PackageReference Include="Microsoft.AspNetCore.Authentication.JwtBearer" Version="9.*" />
    <PackageReference Include="Serilog.AspNetCore" Version="8.*" />
  </ItemGroup>
</Project>
"""
    files[f"src/{ns}.Api/{ns}.Api.csproj"] = f"""<Project Sdk="Microsoft.NET.Sdk.Web">
  <PropertyGroup>
    <TargetFramework>net9.0</TargetFramework>
    <Nullable>enable</Nullable>
    <ImplicitUsings>enable</ImplicitUsings>
  </PropertyGroup>
  <ItemGroup>
    <ProjectReference Include="../{ns}.Application/{ns}.Application.csproj" />
    <ProjectReference Include="../{ns}.Infrastructure/{ns}.Infrastructure.csproj" />
  </ItemGroup>
  <ItemGroup>
    <PackageReference Include="Swashbuckle.AspNetCore" Version="6.*" />
    <PackageReference Include="OpenTelemetry.Extensions.Hosting" Version="1.*" />
    <PackageReference Include="OpenTelemetry.Instrumentation.AspNetCore" Version="1.*" />
    <PackageReference Include="OpenTelemetry.Exporter.OpenTelemetryProtocol" Version="1.*" />
    <PackageReference Include="AspNetCore.HealthChecks.NpgSql" Version="8.*" />
  </ItemGroup>
</Project>
"""
    files[f"tests/{ns}.Tests/{ns}.Tests.csproj"] = f"""<Project Sdk="Microsoft.NET.Sdk">
  <PropertyGroup>
    <TargetFramework>net9.0</TargetFramework>
    <Nullable>enable</Nullable>
    <ImplicitUsings>enable</ImplicitUsings>
    <IsPackable>false</IsPackable>
  </PropertyGroup>
  <ItemGroup>
    <ProjectReference Include="../../src/{ns}.Application/{ns}.Application.csproj" />
    <ProjectReference Include="../../src/{ns}.Infrastructure/{ns}.Infrastructure.csproj" />
    <ProjectReference Include="../../src/{ns}.Api/{ns}.Api.csproj" />
  </ItemGroup>
  <ItemGroup>
    <PackageReference Include="Microsoft.NET.Test.Sdk" Version="17.*" />
    <PackageReference Include="xunit" Version="2.*" />
    <PackageReference Include="xunit.runner.visualstudio" Version="2.*" />
    <PackageReference Include="Moq" Version="4.*" />
    <PackageReference Include="FluentAssertions" Version="6.*" />
    <PackageReference Include="Microsoft.AspNetCore.Mvc.Testing" Version="9.*" />
  </ItemGroup>
</Project>
"""
    files["global.json"] = json.dumps({"sdk": {"version": "9.0.0", "rollForward": "latestMinor"}}, indent=2) + "\n"
    files[".editorconfig"] = "root = true\n\n[*.cs]\nindent_style = space\nindent_size = 4\nend_of_line = lf\ncharset = utf-8\ntrim_trailing_whitespace = true\ninsert_final_newline = true\ndotnet_sort_system_directives_first = true\n"
    return files


def _generate_domain_layer(ns: str, entities: list[str]) -> dict[str, str]:
    """Returns BaseEntity, Result<T>, DomainException, entity classes, repository interfaces."""
    files: dict[str, str] = {}

    files[f"src/{ns}.Domain/Common/BaseEntity.cs"] = f"""namespace {ns}.Domain.Common;

public abstract class BaseEntity
{{
    public Guid Id {{ get; protected init; }} = Guid.NewGuid();
    public DateTime CreatedAt {{ get; protected set; }} = DateTime.UtcNow;
    public DateTime UpdatedAt {{ get; protected set; }} = DateTime.UtcNow;
    public string CreatedBy {{ get; protected set; }} = string.Empty;
    public string? UpdatedBy {{ get; protected set; }}
    public bool IsDeleted {{ get; protected set; }}

    protected void SetUpdated(string? by = null) {{ UpdatedAt = DateTime.UtcNow; UpdatedBy = by; }}
    protected void SoftDelete() => IsDeleted = true;
}}
"""
    files[f"src/{ns}.Domain/Common/Result.cs"] = f"""namespace {ns}.Domain.Common;

public sealed record Result<T>
{{
    public bool IsSuccess {{ get; }}
    public T? Value {{ get; }}
    public string? Error {{ get; }}
    private Result(bool ok, T? val, string? err) => (IsSuccess, Value, Error) = (ok, val, err);
    public static Result<T> Success(T value) => new(true, value, null);
    public static Result<T> Failure(string error) => new(false, default, error);
}}
"""
    files[f"src/{ns}.Domain/Exceptions/DomainException.cs"] = f"""namespace {ns}.Domain.Exceptions;

public class DomainException(string message) : Exception(message);
public class NotFoundException(string entity, object key) : DomainException($"{{entity}} '{{key}}' was not found.");
public class ConflictException(string message) : DomainException(message);
"""
    files[f"src/{ns}.Domain/Interfaces/IUnitOfWork.cs"] = f"""namespace {ns}.Domain.Interfaces;
public interface IUnitOfWork {{ Task<int> SaveChangesAsync(CancellationToken ct = default); }}
"""
    for e in entities:
        files[f"src/{ns}.Domain/Entities/{e}.cs"] = f"""using {ns}.Domain.Common;

namespace {ns}.Domain.Entities;

public class {e} : BaseEntity
{{
    public string Name {{ get; private set; }} = string.Empty;
    public string Description {{ get; private set; }} = string.Empty;
    public {e}Status Status {{ get; private set; }} = {e}Status.Active;

    protected {e}() {{ }}

    public static {e} Create(string name, string description, string createdBy)
    {{
        ArgumentException.ThrowIfNullOrWhiteSpace(name, nameof(name));
        return new {e} {{ Name = name, Description = description, CreatedBy = createdBy }};
    }}

    public void Update(string name, string description, string updatedBy)
    {{
        ArgumentException.ThrowIfNullOrWhiteSpace(name, nameof(name));
        Name = name; Description = description; SetUpdated(updatedBy);
    }}

    public void Deactivate(string updatedBy) {{ Status = {e}Status.Inactive; SetUpdated(updatedBy); }}
}}

public enum {e}Status {{ Active = 1, Inactive = 2, Archived = 3 }}
"""
        files[f"src/{ns}.Domain/Interfaces/I{e}Repository.cs"] = f"""using {ns}.Domain.Entities;

namespace {ns}.Domain.Interfaces;

public interface I{e}Repository
{{
    Task<{e}?> GetByIdAsync(Guid id, CancellationToken ct = default);
    Task<IReadOnlyList<{e}>> GetAllAsync(CancellationToken ct = default);
    Task<{e}> AddAsync({e} entity, CancellationToken ct = default);
    Task UpdateAsync({e} entity, CancellationToken ct = default);
    Task DeleteAsync(Guid id, CancellationToken ct = default);
    Task<bool> ExistsAsync(Guid id, CancellationToken ct = default);
}}
"""
    return files


def _generate_application_layer(ns: str, entities: list[str]) -> dict[str, str]:
    """Returns CQRS Commands/Queries/Handlers/Validators, DTOs, AutoMapper profiles, DI."""
    files: dict[str, str] = {}
    for e in entities:
        files[f"src/{ns}.Application/{e}/DTOs/{e}Dto.cs"] = f"""namespace {ns}.Application.{e}.DTOs;
public record {e}Dto(Guid Id, string Name, string Description, string Status, DateTime CreatedAt, string CreatedBy);
"""
        files[f"src/{ns}.Application/{e}/{e}MappingProfile.cs"] = f"""using AutoMapper;
using {ns}.Application.{e}.DTOs;
using {ns}.Domain.Entities;

namespace {ns}.Application.{e};
public class {e}MappingProfile : Profile
{{
    public {e}MappingProfile() =>
        CreateMap<{e}, {e}Dto>().ForMember(d => d.Status, o => o.MapFrom(s => s.Status.ToString()));
}}
"""
        # GetAll query
        files[f"src/{ns}.Application/{e}/Queries/GetAll{e}s/GetAll{e}sQuery.cs"] = f"""using MediatR;
using {ns}.Application.{e}.DTOs;
namespace {ns}.Application.{e}.Queries.GetAll{e}s;
public record GetAll{e}sQuery : IRequest<IReadOnlyList<{e}Dto>>;
"""
        files[f"src/{ns}.Application/{e}/Queries/GetAll{e}s/GetAll{e}sHandler.cs"] = f"""using AutoMapper;
using MediatR;
using {ns}.Application.{e}.DTOs;
using {ns}.Domain.Interfaces;

namespace {ns}.Application.{e}.Queries.GetAll{e}s;
public class GetAll{e}sHandler(I{e}Repository repo, IMapper mapper)
    : IRequestHandler<GetAll{e}sQuery, IReadOnlyList<{e}Dto>>
{{
    public async Task<IReadOnlyList<{e}Dto>> Handle(GetAll{e}sQuery _, CancellationToken ct)
        => mapper.Map<IReadOnlyList<{e}Dto>>(await repo.GetAllAsync(ct));
}}
"""
        # GetById query
        files[f"src/{ns}.Application/{e}/Queries/Get{e}ById/Get{e}ByIdQuery.cs"] = f"""using MediatR;
using {ns}.Application.{e}.DTOs;
namespace {ns}.Application.{e}.Queries.Get{e}ById;
public record Get{e}ByIdQuery(Guid Id) : IRequest<{e}Dto?>;
"""
        files[f"src/{ns}.Application/{e}/Queries/Get{e}ById/Get{e}ByIdHandler.cs"] = f"""using AutoMapper;
using MediatR;
using {ns}.Application.{e}.DTOs;
using {ns}.Domain.Exceptions;
using {ns}.Domain.Interfaces;

namespace {ns}.Application.{e}.Queries.Get{e}ById;
public class Get{e}ByIdHandler(I{e}Repository repo, IMapper mapper)
    : IRequestHandler<Get{e}ByIdQuery, {e}Dto?>
{{
    public async Task<{e}Dto?> Handle(Get{e}ByIdQuery q, CancellationToken ct)
    {{
        var entity = await repo.GetByIdAsync(q.Id, ct) ?? throw new NotFoundException(nameof({e}), q.Id);
        return mapper.Map<{e}Dto>(entity);
    }}
}}
"""
        # Create command
        files[f"src/{ns}.Application/{e}/Commands/Create{e}/Create{e}Command.cs"] = f"""using MediatR;
using {ns}.Application.{e}.DTOs;
namespace {ns}.Application.{e}.Commands.Create{e};
public record Create{e}Command(string Name, string Description, string UserId) : IRequest<{e}Dto>;
"""
        files[f"src/{ns}.Application/{e}/Commands/Create{e}/Create{e}Validator.cs"] = f"""using FluentValidation;
namespace {ns}.Application.{e}.Commands.Create{e};
public class Create{e}Validator : AbstractValidator<Create{e}Command>
{{
    public Create{e}Validator()
    {{
        RuleFor(x => x.Name).NotEmpty().MaximumLength(200);
        RuleFor(x => x.Description).NotEmpty().MaximumLength(2000);
    }}
}}
"""
        files[f"src/{ns}.Application/{e}/Commands/Create{e}/Create{e}Handler.cs"] = f"""using AutoMapper;
using MediatR;
using {ns}.Application.{e}.DTOs;
using {ns}.Domain.Entities;
using {ns}.Domain.Interfaces;

namespace {ns}.Application.{e}.Commands.Create{e};
public class Create{e}Handler(I{e}Repository repo, IMapper mapper)
    : IRequestHandler<Create{e}Command, {e}Dto>
{{
    public async Task<{e}Dto> Handle(Create{e}Command cmd, CancellationToken ct)
    {{
        var entity = {e}.Create(cmd.Name, cmd.Description, cmd.UserId);
        await repo.AddAsync(entity, ct);
        return mapper.Map<{e}Dto>(entity);
    }}
}}
"""
        # Update command
        files[f"src/{ns}.Application/{e}/Commands/Update{e}/Update{e}Command.cs"] = f"""using MediatR;
namespace {ns}.Application.{e}.Commands.Update{e};
public record Update{e}Command(Guid Id, string Name, string Description, string UserId) : IRequest;
"""
        files[f"src/{ns}.Application/{e}/Commands/Update{e}/Update{e}Handler.cs"] = f"""using MediatR;
using {ns}.Domain.Exceptions;
using {ns}.Domain.Interfaces;

namespace {ns}.Application.{e}.Commands.Update{e};
public class Update{e}Handler(I{e}Repository repo) : IRequestHandler<Update{e}Command>
{{
    public async Task Handle(Update{e}Command cmd, CancellationToken ct)
    {{
        var entity = await repo.GetByIdAsync(cmd.Id, ct) ?? throw new NotFoundException(nameof({e}), cmd.Id);
        entity.Update(cmd.Name, cmd.Description, cmd.UserId);
        await repo.UpdateAsync(entity, ct);
    }}
}}
"""
        # Delete command
        files[f"src/{ns}.Application/{e}/Commands/Delete{e}/Delete{e}Command.cs"] = f"""using MediatR;
namespace {ns}.Application.{e}.Commands.Delete{e};
public record Delete{e}Command(Guid Id) : IRequest;
"""
        files[f"src/{ns}.Application/{e}/Commands/Delete{e}/Delete{e}Handler.cs"] = f"""using MediatR;
using {ns}.Domain.Exceptions;
using {ns}.Domain.Interfaces;

namespace {ns}.Application.{e}.Commands.Delete{e};
public class Delete{e}Handler(I{e}Repository repo) : IRequestHandler<Delete{e}Command>
{{
    public async Task Handle(Delete{e}Command cmd, CancellationToken ct)
    {{
        if (!await repo.ExistsAsync(cmd.Id, ct)) throw new NotFoundException(nameof({e}), cmd.Id);
        await repo.DeleteAsync(cmd.Id, ct);
    }}
}}
"""
    files[f"src/{ns}.Application/DependencyInjection.cs"] = f"""using FluentValidation;
using Microsoft.Extensions.DependencyInjection;

namespace {ns}.Application;
public static class DependencyInjection
{{
    public static IServiceCollection AddApplication(this IServiceCollection services)
    {{
        services.AddMediatR(cfg => cfg.RegisterServicesFromAssembly(typeof(DependencyInjection).Assembly));
        services.AddAutoMapper(typeof(DependencyInjection).Assembly);
        services.AddValidatorsFromAssembly(typeof(DependencyInjection).Assembly);
        return services;
    }}
}}
"""
    return files


def _generate_infrastructure_layer(ns: str, entities: list[str], database: str) -> dict[str, str]:
    """Returns DbContext, generic repo, entity repos + EF configurations, Keycloak transformer, DI."""
    files: dict[str, str] = {}
    use_db = {"postgres": "UseNpgsql", "sqlserver": "UseSqlServer", "sqlite": "UseSqlite"}.get(database.lower(), "UseNpgsql")
    dbsets = "\n    ".join(f"public DbSet<{e}> {e}s => Set<{e}>();" for e in entities)

    files[f"src/{ns}.Infrastructure/Persistence/AppDbContext.cs"] = f"""using Microsoft.EntityFrameworkCore;
using {ns}.Domain.Entities;
using {ns}.Domain.Interfaces;

namespace {ns}.Infrastructure.Persistence;
public class AppDbContext(DbContextOptions<AppDbContext> options) : DbContext(options), IUnitOfWork
{{
    {dbsets}

    protected override void OnModelCreating(ModelBuilder b) =>
        b.ApplyConfigurationsFromAssembly(typeof(AppDbContext).Assembly);

    public override Task<int> SaveChangesAsync(CancellationToken ct = default)
    {{
        foreach (var e in ChangeTracker.Entries())
            if (e.State == EntityState.Modified) e.Property("UpdatedAt").CurrentValue = DateTime.UtcNow;
        return base.SaveChangesAsync(ct);
    }}
}}
"""
    files[f"src/{ns}.Infrastructure/Persistence/Repositories/GenericRepository.cs"] = f"""using Microsoft.EntityFrameworkCore;
using {ns}.Infrastructure.Persistence;

namespace {ns}.Infrastructure.Persistence.Repositories;
public abstract class GenericRepository<T>(AppDbContext ctx) where T : class
{{
    protected readonly AppDbContext Ctx = ctx;
    public virtual Task<T?> GetByIdAsync(Guid id, CancellationToken ct = default) => Ctx.Set<T>().FindAsync([id], ct).AsTask();
    public virtual async Task<IReadOnlyList<T>> GetAllAsync(CancellationToken ct = default) => await Ctx.Set<T>().AsNoTracking().ToListAsync(ct);
    public virtual async Task<T> AddAsync(T entity, CancellationToken ct = default) {{ await Ctx.Set<T>().AddAsync(entity, ct); await Ctx.SaveChangesAsync(ct); return entity; }}
    public virtual async Task UpdateAsync(T entity, CancellationToken ct = default) {{ Ctx.Set<T>().Update(entity); await Ctx.SaveChangesAsync(ct); }}
    public virtual async Task DeleteAsync(Guid id, CancellationToken ct = default) {{ var e = await GetByIdAsync(id, ct) ?? throw new KeyNotFoundException(); Ctx.Set<T>().Remove(e); await Ctx.SaveChangesAsync(ct); }}
    public virtual async Task<bool> ExistsAsync(Guid id, CancellationToken ct = default) => await Ctx.Set<T>().FindAsync([id], ct) is not null;
}}
"""
    for e in entities:
        files[f"src/{ns}.Infrastructure/Persistence/Repositories/{e}Repository.cs"] = f"""using {ns}.Domain.Entities;
using {ns}.Domain.Interfaces;
using {ns}.Infrastructure.Persistence;

namespace {ns}.Infrastructure.Persistence.Repositories;
public class {e}Repository(AppDbContext ctx) : GenericRepository<{e}>(ctx), I{e}Repository;
"""
        files[f"src/{ns}.Infrastructure/Persistence/Configurations/{e}Configuration.cs"] = f"""using Microsoft.EntityFrameworkCore;
using Microsoft.EntityFrameworkCore.Metadata.Builders;
using {ns}.Domain.Entities;

namespace {ns}.Infrastructure.Persistence.Configurations;
public class {e}Configuration : IEntityTypeConfiguration<{e}>
{{
    public void Configure(EntityTypeBuilder<{e}> b)
    {{
        b.ToTable("{e.lower()}s");
        b.HasKey(x => x.Id);
        b.Property(x => x.Name).IsRequired().HasMaxLength(200);
        b.Property(x => x.Description).HasMaxLength(2000);
        b.Property(x => x.CreatedBy).IsRequired().HasMaxLength(100);
        b.HasQueryFilter(x => !x.IsDeleted);
    }}
}}
"""
    files[f"src/{ns}.Infrastructure/Identity/KeycloakClaimsTransformer.cs"] = f"""using System.Security.Claims;
using System.Text.Json;
using Microsoft.AspNetCore.Authentication;

namespace {ns}.Infrastructure.Identity;
/// <summary>Maps Keycloak realm_access.roles → ClaimTypes.Role.</summary>
public class KeycloakClaimsTransformer : IClaimsTransformation
{{
    public Task<ClaimsPrincipal> TransformAsync(ClaimsPrincipal principal)
    {{
        var identity = (ClaimsIdentity)principal.Identity!;
        var raw = identity.FindFirst("realm_access")?.Value;
        if (raw is null) return Task.FromResult(principal);
        var doc = JsonDocument.Parse(raw);
        if (doc.RootElement.TryGetProperty("roles", out var roles))
            foreach (var r in roles.EnumerateArray())
                identity.AddClaim(new Claim(ClaimTypes.Role, r.GetString()!));
        return Task.FromResult(principal);
    }}
}}
"""
    repo_regs = "\n        ".join(f"services.AddScoped<I{e}Repository, {e}Repository>();" for e in entities)
    files[f"src/{ns}.Infrastructure/DependencyInjection.cs"] = f"""using Microsoft.AspNetCore.Authentication;
using Microsoft.AspNetCore.Authentication.JwtBearer;
using Microsoft.EntityFrameworkCore;
using Microsoft.Extensions.Configuration;
using Microsoft.Extensions.DependencyInjection;
using {ns}.Domain.Interfaces;
using {ns}.Infrastructure.Identity;
using {ns}.Infrastructure.Persistence;
using {ns}.Infrastructure.Persistence.Repositories;

namespace {ns}.Infrastructure;
public static class DependencyInjection
{{
    public static IServiceCollection AddInfrastructure(this IServiceCollection services, IConfiguration config)
    {{
        services.AddDbContext<AppDbContext>(o =>
            o.{use_db}(config.GetConnectionString("DefaultConnection"),
                b => b.MigrationsAssembly(typeof(AppDbContext).Assembly.FullName)));
        services.AddScoped<IUnitOfWork>(p => p.GetRequiredService<AppDbContext>());
        {repo_regs}
        services.AddAuthentication(JwtBearerDefaults.AuthenticationScheme)
            .AddJwtBearer(o =>
            {{
                o.Authority = config["Keycloak:Authority"];
                o.Audience  = config["Keycloak:Audience"];
                o.RequireHttpsMetadata = true;
                o.TokenValidationParameters.ClockSkew = TimeSpan.FromSeconds(30);
            }});
        services.AddTransient<IClaimsTransformation, KeycloakClaimsTransformer>();
        return services;
    }}
}}
"""
    return files


def _generate_api_layer(ns: str, entities: list[str]) -> dict[str, str]:
    """Returns controllers, ExceptionMiddleware, Program.cs, appsettings.json."""
    files: dict[str, str] = {}
    for e in entities:
        files[f"src/{ns}.Api/Controllers/{e}sController.cs"] = f"""using MediatR;
using Microsoft.AspNetCore.Authorization;
using Microsoft.AspNetCore.Mvc;
using {ns}.Application.{e}.Commands.Create{e};
using {ns}.Application.{e}.Commands.Delete{e};
using {ns}.Application.{e}.Commands.Update{e};
using {ns}.Application.{e}.DTOs;
using {ns}.Application.{e}.Queries.Get{e}ById;
using {ns}.Application.{e}.Queries.GetAll{e}s;

namespace {ns}.Api.Controllers;

[ApiController, Route("api/v1/[controller]"), Authorize, Produces("application/json")]
public class {e}sController(IMediator mediator) : ControllerBase
{{
    [HttpGet]
    public async Task<IActionResult> GetAll(CancellationToken ct) => Ok(await mediator.Send(new GetAll{e}sQuery(), ct));

    [HttpGet("{{id:guid}}")]
    public async Task<IActionResult> GetById(Guid id, CancellationToken ct) => Ok(await mediator.Send(new Get{e}ByIdQuery(id), ct));

    [HttpPost]
    public async Task<IActionResult> Create([FromBody] Create{e}Command cmd, CancellationToken ct)
    {{
        var userId = User.FindFirst(System.Security.Claims.ClaimTypes.NameIdentifier)?.Value ?? "anonymous";
        var result = await mediator.Send(cmd with {{ UserId = userId }}, ct);
        return CreatedAtAction(nameof(GetById), new {{ id = result.Id }}, result);
    }}

    [HttpPut("{{id:guid}}")]
    public async Task<IActionResult> Update(Guid id, [FromBody] Update{e}Command cmd, CancellationToken ct)
    {{
        var userId = User.FindFirst(System.Security.Claims.ClaimTypes.NameIdentifier)?.Value ?? "anonymous";
        await mediator.Send(cmd with {{ Id = id, UserId = userId }}, ct);
        return NoContent();
    }}

    [HttpDelete("{{id:guid}}")]
    public async Task<IActionResult> Delete(Guid id, CancellationToken ct)
    {{
        await mediator.Send(new Delete{e}Command(id), ct);
        return NoContent();
    }}
}}
"""
    files[f"src/{ns}.Api/Middleware/ExceptionMiddleware.cs"] = f"""using System.Net;
using System.Text.Json;
using {ns}.Domain.Exceptions;

namespace {ns}.Api.Middleware;
public class ExceptionMiddleware(RequestDelegate next, ILogger<ExceptionMiddleware> logger)
{{
    public async Task InvokeAsync(HttpContext ctx)
    {{
        try {{ await next(ctx); }}
        catch (Exception ex)
        {{
            logger.LogError(ex, "Unhandled exception on {{Method}} {{Path}}", ctx.Request.Method, ctx.Request.Path);
            ctx.Response.ContentType = "application/json";
            ctx.Response.StatusCode = ex switch
            {{
                NotFoundException => (int)HttpStatusCode.NotFound,
                ConflictException => (int)HttpStatusCode.Conflict,
                DomainException   => (int)HttpStatusCode.BadRequest,
                _                 => (int)HttpStatusCode.InternalServerError,
            }};
            await ctx.Response.WriteAsync(JsonSerializer.Serialize(new {{ error = ex.Message, traceId = ctx.TraceIdentifier }}));
        }}
    }}
}}
"""
    svc = ns.lower().replace(".", "-")
    files[f"src/{ns}.Api/Program.cs"] = f"""using OpenTelemetry.Resources;
using OpenTelemetry.Trace;
using Serilog;
using {ns}.Api.Middleware;
using {ns}.Application;
using {ns}.Infrastructure;

var builder = WebApplication.CreateBuilder(args);

Log.Logger = new LoggerConfiguration().ReadFrom.Configuration(builder.Configuration)
    .Enrich.FromLogContext().WriteTo.Console().CreateLogger();
builder.Host.UseSerilog();

builder.Services.AddApplication();
builder.Services.AddInfrastructure(builder.Configuration);
builder.Services.AddControllers();
builder.Services.AddEndpointsApiExplorer();
builder.Services.AddSwaggerGen(c =>
{{
    c.SwaggerDoc("v1", new() {{ Title = "{ns} API", Version = "v1" }});
    c.AddSecurityDefinition("Bearer", new() {{ Type = Microsoft.OpenApi.Models.SecuritySchemeType.Http, Scheme = "bearer", BearerFormat = "JWT" }});
    c.AddSecurityRequirement(new() {{ {{ new() {{ Reference = new() {{ Type = Microsoft.OpenApi.Models.ReferenceType.SecurityScheme, Id = "Bearer" }} }}, Array.Empty<string>() }} }});
}});

builder.Services.AddOpenTelemetry()
    .WithTracing(t => t
        .SetResourceBuilder(ResourceBuilder.CreateDefault().AddService("{svc}", serviceVersion: "1.0.0"))
        .AddAspNetCoreInstrumentation()
        .AddOtlpExporter(o => o.Endpoint = new Uri(builder.Configuration["Otel:Endpoint"] ?? "http://localhost:4317")));

builder.Services.AddHealthChecks();
builder.Services.AddAuthorization();

var app = builder.Build();
app.UseMiddleware<ExceptionMiddleware>();
if (app.Environment.IsDevelopment()) {{ app.UseSwagger(); app.UseSwaggerUI(); }}
app.UseHttpsRedirection();
app.UseSerilogRequestLogging();
app.UseAuthentication();
app.UseAuthorization();
app.MapControllers();
app.MapHealthChecks("/health/live");
app.MapHealthChecks("/health/ready");
app.Run();

public partial class Program {{ }}
"""
    ns_db = ns.lower().replace(".", "_")
    files[f"src/{ns}.Api/appsettings.json"] = json.dumps({
        "ConnectionStrings": {"DefaultConnection": f"Host=localhost;Database={ns_db};Username=postgres;Password=postgres"},
        "Keycloak": {"Authority": "https://auth.adports.ae/realms/adports-prod", "Audience": f"{svc}-api"},
        "Otel": {"Endpoint": "http://localhost:4317"},
        "Serilog": {"MinimumLevel": {"Default": "Information", "Override": {"Microsoft": "Warning"}}},
        "AllowedHosts": "*",
    }, indent=2)
    files[f"src/{ns}.Api/appsettings.Development.json"] = json.dumps({
        "Keycloak": {"RequireHttpsMetadata": False, "Authority": "http://localhost:8080/realms/dev"},
        "Serilog": {"MinimumLevel": {"Default": "Debug"}},
    }, indent=2)
    return files


def _generate_tests(ns: str, entities: list[str]) -> dict[str, str]:
    """Returns xUnit unit tests per entity + integration test."""
    files: dict[str, str] = {}
    for e in entities:
        files[f"tests/{ns}.Tests/Unit/{e}/Create{e}HandlerTests.cs"] = f"""using AutoMapper;
using FluentAssertions;
using Moq;
using {ns}.Application.{e}.Commands.Create{e};
using {ns}.Domain.Entities;
using {ns}.Domain.Interfaces;
using Xunit;

namespace {ns}.Tests.Unit.{e};
public class Create{e}HandlerTests
{{
    private readonly Mock<I{e}Repository> _repo = new();
    private readonly Mock<IMapper>        _mapper = new();

    [Fact]
    public async Task Handle_ValidCommand_CallsRepository()
    {{
        var entity = {e}.Create("Test", "Desc", "user-1");
        _repo.Setup(r => r.AddAsync(It.IsAny<{e}>(), default)).ReturnsAsync(entity);
        await new Create{e}Handler(_repo.Object, _mapper.Object)
            .Handle(new Create{e}Command("Test", "Desc", "user-1"), default);
        _repo.Verify(r => r.AddAsync(It.IsAny<{e}>(), default), Times.Once);
    }}

    [Theory, InlineData(""), InlineData("   ")]
    public async Task Handle_EmptyName_ThrowsArgumentException(string name) =>
        await Assert.ThrowsAnyAsync<ArgumentException>(
            () => new Create{e}Handler(_repo.Object, _mapper.Object)
                      .Handle(new Create{e}Command(name, "Desc", "user-1"), default));
}}
"""
    inline_routes = "\n    ".join(f'[InlineData("api/v1/{e.lower()}s")]' for e in entities)
    files[f"tests/{ns}.Tests/Integration/ApiIntegrationTests.cs"] = f"""using System.Net;
using FluentAssertions;
using Microsoft.AspNetCore.Mvc.Testing;
using Xunit;

namespace {ns}.Tests.Integration;
public class ApiIntegrationTests(WebApplicationFactory<Program> factory)
    : IClassFixture<WebApplicationFactory<Program>>
{{
    private readonly HttpClient _client = factory.CreateClient();

    [Fact]
    public async Task HealthCheck_Returns200() =>
        (await _client.GetAsync("/health/live")).StatusCode.Should().Be(HttpStatusCode.OK);

    [Theory]
    {inline_routes}
    public async Task ProtectedEndpoints_WithoutToken_Return401(string path) =>
        (await _client.GetAsync(path)).StatusCode.Should().Be(HttpStatusCode.Unauthorized);
}}
"""
    return files


def _generate_devops_files(service_name: str, ns: str) -> dict[str, str]:
    """Returns Dockerfile, docker-compose.yml, .gitlab-ci.yml, .gitignore, README.md."""
    files: dict[str, str] = {}
    svc = service_name.lower()
    ns_db = ns.lower().replace(".", "_")
    ns_svc = ns.lower().replace(".", "-")

    files["Dockerfile"] = f"""FROM mcr.microsoft.com/dotnet/sdk:9.0 AS build
WORKDIR /app
COPY *.sln .
COPY src/ src/
RUN dotnet restore && dotnet publish src/{ns}.Api/{ns}.Api.csproj -c Release -o /publish --no-restore

FROM mcr.microsoft.com/dotnet/aspnet:9.0-alpine AS runtime
WORKDIR /app
RUN adduser -D appuser && chown -R appuser /app
USER appuser
COPY --from=build /publish .
EXPOSE 8080
ENV ASPNETCORE_URLS=http://+:8080
ENTRYPOINT ["dotnet", "{ns}.Api.dll"]
"""
    files["docker-compose.yml"] = f"""version: '3.9'
services:
  api:
    build: .
    ports: ["8080:8080"]
    environment:
      ASPNETCORE_ENVIRONMENT: Development
      ConnectionStrings__DefaultConnection: "Host=db;Database={ns_db};Username=postgres;Password=postgres"
      Keycloak__Authority: "http://keycloak:8080/realms/dev"
      Keycloak__Audience: "{ns_svc}-api"
    depends_on:
      db:
        condition: service_healthy
  db:
    image: postgres:16-alpine
    environment:
      POSTGRES_DB: {ns_db}
      POSTGRES_USER: postgres
      POSTGRES_PASSWORD: postgres
    ports: ["5432:5432"]
    healthcheck:
      test: ["CMD-SHELL", "pg_isready -U postgres"]
      interval: 5s
      timeout: 3s
      retries: 10
  keycloak:
    image: quay.io/keycloak/keycloak:25.0
    command: start-dev
    environment:
      KEYCLOAK_ADMIN: admin
      KEYCLOAK_ADMIN_PASSWORD: admin
    ports: ["8080:8080"]
"""
    files[".gitlab-ci.yml"] = f"""stages: [build, test, security, docker, deploy]
variables:
  IMAGE_NAME: $CI_REGISTRY_IMAGE/{svc}

build:
  stage: build
  image: mcr.microsoft.com/dotnet/sdk:9.0
  script: [dotnet restore, dotnet build -c Release --no-restore]

unit-tests:
  stage: test
  image: mcr.microsoft.com/dotnet/sdk:9.0
  script:
    - dotnet test tests/{ns}.Tests -c Release --logger trx --collect:"XPlat Code Coverage"
  coverage: '/Total.*?([0-9]{{1,3}})%/'
  artifacts:
    reports:
      junit: TestResults/*.trx

container-build:
  stage: docker
  image: docker:25
  services: [docker:25-dind]
  script:
    - docker build -t $IMAGE_NAME:$CI_COMMIT_SHORT_SHA .
    - docker login -u $CI_REGISTRY_USER -p $CI_REGISTRY_PASSWORD $CI_REGISTRY
    - docker push $IMAGE_NAME:$CI_COMMIT_SHORT_SHA
  only: [main, develop]

deploy-staging:
  stage: deploy
  script: [helm upgrade --install {svc} ./helm/{svc} --namespace staging --set image.tag=$CI_COMMIT_SHORT_SHA --wait]
  environment: {{name: staging}}
  only: [develop]

deploy-production:
  stage: deploy
  script: [helm upgrade --install {svc} ./helm/{svc} --namespace production --set image.tag=$CI_COMMIT_SHORT_SHA --wait]
  environment: {{name: production}}
  when: manual
  only: [main]
"""
    files[".gitignore"] = "bin/\nobj/\n*.user\n.vs/\n*.suo\n.env\nlogs/\nTestResults/\n*.pfx\n.idea/\nappsettings.*.json\n!appsettings.json\n!appsettings.Development.json\n"
    files["README.md"] = f"""# {service_name}

AD Ports .NET 9 CQRS Microservice — generated by AgentOS.

## Stack
.NET 9 · CQRS (MediatR) · EF Core · PostgreSQL · Keycloak JWT · OpenTelemetry · xUnit

## Quick start
```bash
docker-compose up -d
dotnet ef database update --project src/{ns}.Infrastructure --startup-project src/{ns}.Api
dotnet run --project src/{ns}.Api
# Swagger → http://localhost:5000/swagger
```
"""
    return files


# ─────────────────────────────────────────────────────────────────────────────
# Skill Group
# ─────────────────────────────────────────────────────────────────────────────

from src.layer3_skills.registry import skill_group_registry, SkillGroup  # noqa

skill_group_registry.register(SkillGroup(
    id="dotnet-cqrs",
    label=".NET / CQRS",
    icon="🏗️",
    description=(
        "AD Ports .NET 9 CQRS scaffolding — full Clean Architecture solution with "
        "MediatR, EF Core, Keycloak JWT, OpenTelemetry, xUnit, Dockerfile, and GitLab CI."
    ),
    category="developer-tools",
    connector_type="",
    members=["scaffold_dotnet_cqrs_service"],
    tags=["dotnet", "cqrs", "clean-architecture", "mediatr", "adports"],
    source="python",
))
