"""
layer3_skills/dotnet_skills.py

.NET Application Architect Skills
-----------------------------------
Skills that generate a complete, production-ready .NET Clean Architecture solution
from a plain-English requirements description.

Pipeline flow:
  1. analyze_requirements     → extract entities, features, auth type
  2. plan_dotnet_architecture → decide layers, packages, patterns
  3. generate_solution_files  → .sln + .csproj files
  4. generate_domain_layer    → Entities, Enums, Interfaces, Value Objects
  5. generate_application_layer → Commands/Queries (CQRS), DTOs, Validators
  6. generate_infrastructure_layer → EF Core DbContext, Repositories, JWT
  7. generate_api_layer       → Controllers, Middleware, Program.cs, appsettings
  8. generate_tests           → xUnit unit + integration tests
  9. generate_devops_files    → Dockerfile, docker-compose, GitHub Actions CI/CD
 10. write_solution_to_disk   → Writes ALL generated files to an output directory
"""
from __future__ import annotations
import os, sys, json, textwrap
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "../.."))
from src.layer3_skills.registry import skill


# ─────────────────────────────────────────────────────────────────────────────
# SKILL 1 — Analyze Requirements
# ─────────────────────────────────────────────────────────────────────────────

@skill(
    name="analyze_dotnet_requirements",
    description="Parse plain-English requirements and extract structured metadata: "
                "entities, features, auth type, database, and API style for a .NET app.",
    internal=True,   # pipeline sub-skill — not shown in Skill Store
)
async def analyze_dotnet_requirements(requirements: str, app_name: str) -> str:
    """
    The LLM will call this skill first.
    Returns a structured JSON spec that all subsequent skills use.
    In real usage the LLM itself fills in the analysis; this skill
    normalises and validates the structure.
    """
    # The agent (LLM) will have already reasoned about the requirements.
    # This skill formalises the output schema so downstream skills get
    # a consistent contract.
    spec = {
        "app_name": app_name,
        "requirements_summary": requirements,
        "architecture": "Clean Architecture",          # Domain / Application / Infrastructure / API
        "api_style": "REST",                           # REST | gRPC | GraphQL
        "auth": "JWT Bearer",                          # JWT Bearer | API Key | None | OAuth2
        "database": "SQL Server",                      # SQL Server | PostgreSQL | SQLite | CosmosDB
        "orm": "Entity Framework Core 8",
        "entities": [],                                # LLM populates — e.g. ["RiskAssessment","Finding","Mitigation"]
        "features": [],                                # e.g. ["CRUD","Audit Trail","File Upload","Background Jobs"]
        "extra_packages": [],                          # e.g. ["FluentValidation","MediatR","Serilog","Hangfire"]
        "test_framework": "xUnit",
        "dotnet_version": "8.0",
        "namespace_root": app_name.replace(" ", "").replace("-", ""),
    }
    return json.dumps(spec, indent=2)


# ─────────────────────────────────────────────────────────────────────────────
# SKILL 2 — Plan Architecture
# ─────────────────────────────────────────────────────────────────────────────

@skill(
    name="plan_dotnet_architecture",
    description="Given a structured requirements spec JSON, produce a detailed project "
                "plan: folder structure, project names, NuGet packages, and layer responsibilities.",
    internal=True,
)
async def plan_dotnet_architecture(spec_json: str) -> str:
    spec = json.loads(spec_json)
    ns = spec["namespace_root"]
    name = spec["app_name"]

    plan = {
        "solution_name": f"{ns}.sln",
        "projects": [
            {
                "name": f"{ns}.Domain",
                "type": "classlib",
                "folder": "src/Domain",
                "packages": [],
                "responsibilities": "Entities, Value Objects, Domain Events, Interfaces, Enums"
            },
            {
                "name": f"{ns}.Application",
                "type": "classlib",
                "folder": "src/Application",
                "packages": ["MediatR", "FluentValidation", "AutoMapper"],
                "responsibilities": "CQRS Commands/Queries, DTOs, Validators, Application Interfaces"
            },
            {
                "name": f"{ns}.Infrastructure",
                "type": "classlib",
                "folder": "src/Infrastructure",
                "packages": [
                    "Microsoft.EntityFrameworkCore.SqlServer",
                    "Microsoft.EntityFrameworkCore.Tools",
                    "Microsoft.AspNetCore.Authentication.JwtBearer",
                    "Serilog.AspNetCore",
                    "Polly"
                ],
                "responsibilities": "EF Core DbContext, Repositories, Identity, External Services, Caching"
            },
            {
                "name": f"{ns}.API",
                "type": "webapi",
                "folder": "src/API",
                "packages": [
                    "Swashbuckle.AspNetCore",
                    "Microsoft.AspNetCore.Authentication.JwtBearer",
                    "Serilog.AspNetCore",
                    "HealthChecks.UI"
                ],
                "responsibilities": "Controllers, Middleware, Program.cs, API configuration"
            },
            {
                "name": f"{ns}.Tests.Unit",
                "type": "xunit",
                "folder": "tests/Unit",
                "packages": ["xunit", "Moq", "FluentAssertions"],
                "responsibilities": "Unit tests for Domain and Application layers"
            },
            {
                "name": f"{ns}.Tests.Integration",
                "type": "xunit",
                "folder": "tests/Integration",
                "packages": [
                    "xunit", "Microsoft.AspNetCore.Mvc.Testing",
                    "Microsoft.EntityFrameworkCore.InMemory", "FluentAssertions"
                ],
                "responsibilities": "Integration tests for API endpoints"
            }
        ],
        "entities": spec.get("entities", ["Item"]),
        "namespace_root": ns,
        "dotnet_version": spec.get("dotnet_version", "8.0")
    }
    return json.dumps(plan, indent=2)


# ─────────────────────────────────────────────────────────────────────────────
# SKILL 3 — Generate Solution & Project Files
# ─────────────────────────────────────────────────────────────────────────────

@skill(
    name="generate_solution_files",
    description="Generate the .sln file content and all .csproj project files "
                "from the architecture plan JSON. Returns a dict of {file_path: content}.",
    internal=True,
)
async def generate_solution_files(plan_json: str) -> str:
    plan = json.loads(plan_json)
    ns = plan["namespace_root"]
    ver = plan["dotnet_version"]
    files: dict[str, str] = {}

    # ── .csproj for each project ──────────────────────────────────────────
    for proj in plan["projects"]:
        proj_name = proj["name"]
        proj_type = proj["type"]
        folder = proj["folder"]
        packages = proj["packages"]

        sdk = "Microsoft.NET.Sdk.Web" if proj_type == "webapi" else "Microsoft.NET.Sdk"
        output_type = "<OutputType>Exe</OutputType>\n    " if proj_type == "webapi" else ""

        pkg_refs = "\n    ".join(
            f'<PackageReference Include="{p}" Version="*" />' for p in packages
        )

        # project references (Application refs Domain, Infrastructure refs Application, API refs both)
        proj_refs = ""
        if "Application" in proj_name:
            proj_refs = f'<ProjectReference Include="../../src/Domain/{ns}.Domain.csproj" />'
        elif "Infrastructure" in proj_name:
            proj_refs = f'<ProjectReference Include="../../src/Domain/{ns}.Domain.csproj" />\n    <ProjectReference Include="../../src/Application/{ns}.Application.csproj" />'
        elif "API" in proj_name:
            proj_refs = f'<ProjectReference Include="../../src/Domain/{ns}.Domain.csproj" />\n    <ProjectReference Include="../../src/Application/{ns}.Application.csproj" />\n    <ProjectReference Include="../../src/Infrastructure/{ns}.Infrastructure.csproj" />'
        elif "Tests" in proj_name:
            proj_refs = f'<ProjectReference Include="../../src/API/{ns}.API.csproj" />'

        csproj = f"""<Project Sdk="{sdk}">
  <PropertyGroup>
    {output_type}<TargetFramework>net{ver}</TargetFramework>
    <Nullable>enable</Nullable>
    <ImplicitUsings>enable</ImplicitUsings>
    <RootNamespace>{proj_name}</RootNamespace>
  </PropertyGroup>
  <ItemGroup>
    {pkg_refs}
  </ItemGroup>
  <ItemGroup>
    {proj_refs}
  </ItemGroup>
</Project>"""

        files[f"{folder}/{proj_name}.csproj"] = csproj.strip()

    return json.dumps(files, indent=2)


# ─────────────────────────────────────────────────────────────────────────────
# SKILL 4 — Generate Domain Layer
# ─────────────────────────────────────────────────────────────────────────────

@skill(
    name="generate_domain_layer",
    description="Generate the Domain layer: base entity, domain entities, enums, "
                "domain interfaces, and domain exceptions. Returns {file_path: content}.",
    internal=True,
)
async def generate_domain_layer(plan_json: str, requirements_summary: str) -> str:
    plan = json.loads(plan_json)
    ns = plan["namespace_root"]
    entities = plan.get("entities", ["Item"])
    files: dict[str, str] = {}

    # ── Base Entity ──────────────────────────────────────────────────────
    files[f"src/Domain/Common/BaseEntity.cs"] = f"""namespace {ns}.Domain.Common;

public abstract class BaseEntity
{{
    public Guid Id {{ get; protected set; }} = Guid.NewGuid();
    public DateTime CreatedAt {{ get; protected set; }} = DateTime.UtcNow;
    public DateTime? UpdatedAt {{ get; protected set; }}
    public string CreatedBy {{ get; protected set; }} = "system";

    protected void SetUpdated() => UpdatedAt = DateTime.UtcNow;
}}"""

    # ── Domain Result (no exceptions crossing layer boundaries) ──────────
    files[f"src/Domain/Common/Result.cs"] = f"""namespace {ns}.Domain.Common;

public class Result<T>
{{
    public bool IsSuccess {{ get; }}
    public T? Value {{ get; }}
    public string Error {{ get; }}

    private Result(bool success, T? value, string error)
        => (IsSuccess, Value, Error) = (success, value, error);

    public static Result<T> Success(T value) => new(true, value, string.Empty);
    public static Result<T> Failure(string error) => new(false, default, error);
}}"""

    # ── Domain Exceptions ────────────────────────────────────────────────
    files[f"src/Domain/Exceptions/DomainException.cs"] = f"""namespace {ns}.Domain.Exceptions;

public class DomainException : Exception
{{
    public DomainException(string message) : base(message) {{ }}
    public DomainException(string message, Exception inner) : base(message, inner) {{ }}
}}

public class NotFoundException : DomainException
{{
    public NotFoundException(string entity, object key)
        : base($"{{entity}} with key '{{key}}' was not found.") {{ }}
}}

public class UnauthorizedException : DomainException
{{
    public UnauthorizedException(string action)
        : base($"You are not authorized to perform: {{action}}") {{ }}
}}"""

    # ── Generate each Entity ─────────────────────────────────────────────
    for entity in entities:
        files[f"src/Domain/Entities/{entity}.cs"] = f"""using {ns}.Domain.Common;

namespace {ns}.Domain.Entities;

/// <summary>
/// {entity} domain entity — generated from requirements:
/// {requirements_summary[:120]}...
/// Add your domain logic, invariants, and business rules here.
/// </summary>
public class {entity} : BaseEntity
{{
    // ── Properties (extend based on your domain) ──────────────────
    public string Name {{ get; private set; }} = string.Empty;
    public string Description {{ get; private set; }} = string.Empty;
    public {entity}Status Status {{ get; private set; }} = {entity}Status.Active;

    // EF Core requires parameterless constructor
    protected {entity}() {{ }}

    public static {entity} Create(string name, string description, string createdBy)
    {{
        ArgumentException.ThrowIfNullOrWhiteSpace(name);
        return new {entity}
        {{
            Name = name,
            Description = description,
            CreatedBy = createdBy
        }};
    }}

    public void Update(string name, string description)
    {{
        Name = name;
        Description = description;
        SetUpdated();
    }}

    public void Deactivate() => Status = {entity}Status.Inactive;
}}

public enum {entity}Status
{{
    Active = 1,
    Inactive = 2,
    Archived = 3
}}"""

        # Repository Interface in Domain (Dependency Inversion)
        files[f"src/Domain/Interfaces/I{entity}Repository.cs"] = f"""using {ns}.Domain.Common;
using {ns}.Domain.Entities;

namespace {ns}.Domain.Interfaces;

public interface I{entity}Repository
{{
    Task<{entity}?> GetByIdAsync(Guid id, CancellationToken ct = default);
    Task<IReadOnlyList<{entity}>> GetAllAsync(CancellationToken ct = default);
    Task<{entity}> AddAsync({entity} entity, CancellationToken ct = default);
    Task UpdateAsync({entity} entity, CancellationToken ct = default);
    Task DeleteAsync(Guid id, CancellationToken ct = default);
    Task<bool> ExistsAsync(Guid id, CancellationToken ct = default);
}}"""

    return json.dumps(files, indent=2)


# ─────────────────────────────────────────────────────────────────────────────
# SKILL 5 — Generate Application Layer (CQRS + MediatR)
# ─────────────────────────────────────────────────────────────────────────────

@skill(
    name="generate_application_layer",
    description="Generate Application layer: MediatR CQRS commands/queries, DTOs, "
                "FluentValidation validators, and AutoMapper profiles. Returns {file_path: content}.",
    internal=True,
)
async def generate_application_layer(plan_json: str) -> str:
    plan = json.loads(plan_json)
    ns = plan["namespace_root"]
    entities = plan.get("entities", ["Item"])
    files: dict[str, str] = {}

    for entity in entities:
        e = entity  # shorthand

        # ── DTO ────────────────────────────────────────────────────────
        files[f"src/Application/{e}/DTOs/{e}Dto.cs"] = f"""namespace {ns}.Application.{e}.DTOs;

public record {e}Dto(
    Guid Id,
    string Name,
    string Description,
    string Status,
    DateTime CreatedAt,
    string CreatedBy
);"""

        # ── AutoMapper Profile ─────────────────────────────────────────
        files[f"src/Application/{e}/{e}MappingProfile.cs"] = f"""using AutoMapper;
using {ns}.Application.{e}.DTOs;
using {ns}.Domain.Entities;

namespace {ns}.Application.{e};

public class {e}MappingProfile : Profile
{{
    public {e}MappingProfile()
    {{
        CreateMap<{e}, {e}Dto>()
            .ForMember(d => d.Status, o => o.MapFrom(s => s.Status.ToString()));
    }}
}}"""

        # ── Query: GetAll ─────────────────────────────────────────────
        files[f"src/Application/{e}/Queries/GetAll{e}s/GetAll{e}sQuery.cs"] = f"""using MediatR;
using {ns}.Application.{e}.DTOs;

namespace {ns}.Application.{e}.Queries.GetAll{e}s;

public record GetAll{e}sQuery : IRequest<IReadOnlyList<{e}Dto>>;"""

        files[f"src/Application/{e}/Queries/GetAll{e}s/GetAll{e}sHandler.cs"] = f"""using AutoMapper;
using MediatR;
using {ns}.Application.{e}.DTOs;
using {ns}.Domain.Interfaces;

namespace {ns}.Application.{e}.Queries.GetAll{e}s;

public class GetAll{e}sHandler : IRequestHandler<GetAll{e}sQuery, IReadOnlyList<{e}Dto>>
{{
    private readonly I{e}Repository _repo;
    private readonly IMapper _mapper;

    public GetAll{e}sHandler(I{e}Repository repo, IMapper mapper)
        => (_repo, _mapper) = (repo, mapper);

    public async Task<IReadOnlyList<{e}Dto>> Handle(GetAll{e}sQuery request, CancellationToken ct)
    {{
        var entities = await _repo.GetAllAsync(ct);
        return _mapper.Map<IReadOnlyList<{e}Dto>>(entities);
    }}
}}"""

        # ── Command: Create ────────────────────────────────────────────
        files[f"src/Application/{e}/Commands/Create{e}/Create{e}Command.cs"] = f"""using MediatR;
using {ns}.Application.{e}.DTOs;

namespace {ns}.Application.{e}.Commands.Create{e};

public record Create{e}Command(
    string Name,
    string Description,
    string UserId
) : IRequest<{e}Dto>;"""

        files[f"src/Application/{e}/Commands/Create{e}/Create{e}Validator.cs"] = f"""using FluentValidation;

namespace {ns}.Application.{e}.Commands.Create{e};

public class Create{e}Validator : AbstractValidator<Create{e}Command>
{{
    public Create{e}Validator()
    {{
        RuleFor(x => x.Name)
            .NotEmpty().WithMessage("Name is required.")
            .MaximumLength(200).WithMessage("Name must not exceed 200 characters.");

        RuleFor(x => x.Description)
            .NotEmpty().WithMessage("Description is required.")
            .MaximumLength(2000).WithMessage("Description must not exceed 2000 characters.");
    }}
}}"""

        files[f"src/Application/{e}/Commands/Create{e}/Create{e}Handler.cs"] = f"""using AutoMapper;
using MediatR;
using {ns}.Application.{e}.DTOs;
using {ns}.Domain.Entities;
using {ns}.Domain.Interfaces;

namespace {ns}.Application.{e}.Commands.Create{e};

public class Create{e}Handler : IRequestHandler<Create{e}Command, {e}Dto>
{{
    private readonly I{e}Repository _repo;
    private readonly IMapper _mapper;

    public Create{e}Handler(I{e}Repository repo, IMapper mapper)
        => (_repo, _mapper) = (repo, mapper);

    public async Task<{e}Dto> Handle(Create{e}Command cmd, CancellationToken ct)
    {{
        var entity = {e}.Create(cmd.Name, cmd.Description, cmd.UserId);
        await _repo.AddAsync(entity, ct);
        return _mapper.Map<{e}Dto>(entity);
    }}
}}"""

    # ── DI Registration ────────────────────────────────────────────────
    files["src/Application/DependencyInjection.cs"] = f"""using FluentValidation;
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
}}"""

    return json.dumps(files, indent=2)


# ─────────────────────────────────────────────────────────────────────────────
# SKILL 6 — Generate Infrastructure Layer
# ─────────────────────────────────────────────────────────────────────────────

@skill(
    name="generate_infrastructure_layer",
    description="Generate Infrastructure layer: EF Core DbContext, generic repository, "
                "entity configurations, JWT service, and DI registration. Returns {file_path: content}.",
    internal=True,
)
async def generate_infrastructure_layer(plan_json: str) -> str:
    plan = json.loads(plan_json)
    ns = plan["namespace_root"]
    entities = plan.get("entities", ["Item"])
    files: dict[str, str] = {}

    # ── DbContext ──────────────────────────────────────────────────────
    dbsets = "\n    ".join(f"public DbSet<{e}> {e}s => Set<{e}>();" for e in entities)
    files["src/Infrastructure/Persistence/AppDbContext.cs"] = f"""using Microsoft.EntityFrameworkCore;
using {ns}.Domain.Entities;

namespace {ns}.Infrastructure.Persistence;

public class AppDbContext : DbContext
{{
    public AppDbContext(DbContextOptions<AppDbContext> options) : base(options) {{ }}

    {dbsets}

    protected override void OnModelCreating(ModelBuilder builder)
    {{
        base.OnModelCreating(builder);
        builder.ApplyConfigurationsFromAssembly(typeof(AppDbContext).Assembly);
    }}

    public override Task<int> SaveChangesAsync(CancellationToken ct = default)
    {{
        // Audit timestamps
        foreach (var entry in ChangeTracker.Entries())
            if (entry.State == EntityState.Modified)
                entry.Property("UpdatedAt").CurrentValue = DateTime.UtcNow;
        return base.SaveChangesAsync(ct);
    }}
}}"""

    # ── Generic Repository ────────────────────────────────────────────
    files["src/Infrastructure/Persistence/Repositories/GenericRepository.cs"] = f"""using Microsoft.EntityFrameworkCore;
using {ns}.Domain.Interfaces;
using {ns}.Infrastructure.Persistence;

namespace {ns}.Infrastructure.Persistence.Repositories;

public class GenericRepository<T> where T : class
{{
    protected readonly AppDbContext _ctx;
    public GenericRepository(AppDbContext ctx) => _ctx = ctx;

    public virtual async Task<T?> GetByIdAsync(Guid id, CancellationToken ct = default)
        => await _ctx.Set<T>().FindAsync(new object[] {{ id }}, ct);

    public virtual async Task<IReadOnlyList<T>> GetAllAsync(CancellationToken ct = default)
        => await _ctx.Set<T>().AsNoTracking().ToListAsync(ct);

    public virtual async Task<T> AddAsync(T entity, CancellationToken ct = default)
    {{
        await _ctx.Set<T>().AddAsync(entity, ct);
        await _ctx.SaveChangesAsync(ct);
        return entity;
    }}

    public virtual async Task UpdateAsync(T entity, CancellationToken ct = default)
    {{
        _ctx.Set<T>().Update(entity);
        await _ctx.SaveChangesAsync(ct);
    }}

    public virtual async Task DeleteAsync(Guid id, CancellationToken ct = default)
    {{
        var entity = await GetByIdAsync(id, ct) ?? throw new KeyNotFoundException();
        _ctx.Set<T>().Remove(entity);
        await _ctx.SaveChangesAsync(ct);
    }}

    public virtual async Task<bool> ExistsAsync(Guid id, CancellationToken ct = default)
        => await _ctx.Set<T>().FindAsync(new object[] {{ id }}, ct) is not null;
}}"""

    # ── Entity-specific repositories ──────────────────────────────────
    for e in entities:
        files[f"src/Infrastructure/Persistence/Repositories/{e}Repository.cs"] = f"""using {ns}.Domain.Entities;
using {ns}.Domain.Interfaces;
using {ns}.Infrastructure.Persistence;

namespace {ns}.Infrastructure.Persistence.Repositories;

public class {e}Repository : GenericRepository<{e}>, I{e}Repository
{{
    public {e}Repository(AppDbContext ctx) : base(ctx) {{ }}
    // Add {e}-specific queries here
}}"""

    # ── JWT Service ──────────────────────────────────────────────────
    files["src/Infrastructure/Identity/JwtService.cs"] = f"""using Microsoft.Extensions.Configuration;
using Microsoft.IdentityModel.Tokens;
using System.IdentityModel.Tokens.Jwt;
using System.Security.Claims;
using System.Text;

namespace {ns}.Infrastructure.Identity;

public interface IJwtService
{{
    string GenerateToken(string userId, string email, IEnumerable<string> roles);
}}

public class JwtService : IJwtService
{{
    private readonly IConfiguration _config;
    public JwtService(IConfiguration config) => _config = config;

    public string GenerateToken(string userId, string email, IEnumerable<string> roles)
    {{
        var key = new SymmetricSecurityKey(Encoding.UTF8.GetBytes(_config["Jwt:Key"]!));
        var creds = new SigningCredentials(key, SecurityAlgorithms.HmacSha256);
        var claims = new List<Claim>
        {{
            new(ClaimTypes.NameIdentifier, userId),
            new(ClaimTypes.Email, email),
        }};
        claims.AddRange(roles.Select(r => new Claim(ClaimTypes.Role, r)));

        var token = new JwtSecurityToken(
            issuer: _config["Jwt:Issuer"],
            audience: _config["Jwt:Audience"],
            claims: claims,
            expires: DateTime.UtcNow.AddHours(8),
            signingCredentials: creds);

        return new JwtSecurityTokenHandler().WriteToken(token);
    }}
}}"""

    # ── DI Registration ──────────────────────────────────────────────
    repo_registrations = "\n        ".join(
        f"services.AddScoped<I{e}Repository, {e}Repository>();" for e in entities
    )
    files["src/Infrastructure/DependencyInjection.cs"] = f"""using Microsoft.EntityFrameworkCore;
using Microsoft.Extensions.Configuration;
using Microsoft.Extensions.DependencyInjection;
using {ns}.Domain.Interfaces;
using {ns}.Infrastructure.Identity;
using {ns}.Infrastructure.Persistence;
using {ns}.Infrastructure.Persistence.Repositories;

namespace {ns}.Infrastructure;

public static class DependencyInjection
{{
    public static IServiceCollection AddInfrastructure(
        this IServiceCollection services, IConfiguration config)
    {{
        services.AddDbContext<AppDbContext>(opts =>
            opts.UseSqlServer(config.GetConnectionString("DefaultConnection"),
                b => b.MigrationsAssembly(typeof(AppDbContext).Assembly.FullName)));

        {repo_registrations}
        services.AddScoped<IJwtService, JwtService>();
        return services;
    }}
}}"""

    return json.dumps(files, indent=2)


# ─────────────────────────────────────────────────────────────────────────────
# SKILL 7 — Generate API Layer
# ─────────────────────────────────────────────────────────────────────────────

@skill(
    name="generate_api_layer",
    description="Generate the API layer: REST controllers for all entities, "
                "Program.cs with full middleware pipeline, appsettings.json, "
                "global error handler, and health checks. Returns {file_path: content}.",
    internal=True,
)
async def generate_api_layer(plan_json: str) -> str:
    plan = json.loads(plan_json)
    ns = plan["namespace_root"]
    entities = plan.get("entities", ["Item"])
    files: dict[str, str] = {}

    # ── Controller per Entity ─────────────────────────────────────────
    for e in entities:
        files[f"src/API/Controllers/{e}sController.cs"] = f"""using MediatR;
using Microsoft.AspNetCore.Authorization;
using Microsoft.AspNetCore.Mvc;
using {ns}.Application.{e}.Commands.Create{e};
using {ns}.Application.{e}.DTOs;
using {ns}.Application.{e}.Queries.GetAll{e}s;

namespace {ns}.API.Controllers;

[ApiController]
[Route("api/v1/[controller]")]
[Authorize]
[Produces("application/json")]
public class {e}sController : ControllerBase
{{
    private readonly IMediator _mediator;
    public {e}sController(IMediator mediator) => _mediator = mediator;

    /// <summary>Get all {e}s</summary>
    [HttpGet]
    [ProducesResponseType(typeof(IReadOnlyList<{e}Dto>), StatusCodes.Status200OK)]
    public async Task<IActionResult> GetAll(CancellationToken ct)
        => Ok(await _mediator.Send(new GetAll{e}sQuery(), ct));

    /// <summary>Create a new {e}</summary>
    [HttpPost]
    [ProducesResponseType(typeof({e}Dto), StatusCodes.Status201Created)]
    [ProducesResponseType(StatusCodes.Status400BadRequest)]
    public async Task<IActionResult> Create([FromBody] Create{e}Command cmd, CancellationToken ct)
    {{
        var userId = User.FindFirst(System.Security.Claims.ClaimTypes.NameIdentifier)?.Value ?? "anonymous";
        var result = await _mediator.Send(cmd with {{ UserId = userId }}, ct);
        return CreatedAtAction(nameof(GetAll), new {{ id = result.Id }}, result);
    }}
}}"""

    # ── Auth Controller ───────────────────────────────────────────────
    files["src/API/Controllers/AuthController.cs"] = f"""using Microsoft.AspNetCore.Mvc;
using {ns}.Infrastructure.Identity;

namespace {ns}.API.Controllers;

[ApiController]
[Route("api/v1/[controller]")]
public class AuthController : ControllerBase
{{
    private readonly IJwtService _jwt;
    public AuthController(IJwtService jwt) => _jwt = jwt;

    [HttpPost("token")]
    public IActionResult Token([FromBody] LoginRequest request)
    {{
        // TODO: Validate credentials against your user store
        // This is a stub — integrate with your identity provider
        if (request.Email == "admin@example.com" && request.Password == "Admin@1234")
        {{
            var token = _jwt.GenerateToken("1", request.Email, ["Admin"]);
            return Ok(new {{ token, expiresIn = 28800 }});
        }}
        return Unauthorized(new {{ message = "Invalid credentials" }});
    }}

    public record LoginRequest(string Email, string Password);
}}"""

    # ── Global Error Handler Middleware ────────────────────────────────
    files["src/API/Middleware/ExceptionMiddleware.cs"] = f"""using System.Net;
using System.Text.Json;
using {ns}.Domain.Exceptions;

namespace {ns}.API.Middleware;

public class ExceptionMiddleware
{{
    private readonly RequestDelegate _next;
    private readonly ILogger<ExceptionMiddleware> _logger;

    public ExceptionMiddleware(RequestDelegate next, ILogger<ExceptionMiddleware> logger)
        => (_next, _logger) = (next, logger);

    public async Task InvokeAsync(HttpContext ctx)
    {{
        try
        {{
            await _next(ctx);
        }}
        catch (Exception ex)
        {{
            _logger.LogError(ex, "Unhandled exception: {{Message}}", ex.Message);
            await HandleExceptionAsync(ctx, ex);
        }}
    }}

    private static async Task HandleExceptionAsync(HttpContext ctx, Exception ex)
    {{
        ctx.Response.ContentType = "application/json";
        ctx.Response.StatusCode = ex switch
        {{
            NotFoundException   => (int)HttpStatusCode.NotFound,
            UnauthorizedException => (int)HttpStatusCode.Forbidden,
            DomainException     => (int)HttpStatusCode.BadRequest,
            _                   => (int)HttpStatusCode.InternalServerError,
        }};

        var response = new {{ error = ex.Message, traceId = ctx.TraceIdentifier }};
        await ctx.Response.WriteAsync(JsonSerializer.Serialize(response));
    }}
}}"""

    # ── Program.cs ────────────────────────────────────────────────────
    files["src/API/Program.cs"] = f"""using System.Text;
using Microsoft.AspNetCore.Authentication.JwtBearer;
using Microsoft.IdentityModel.Tokens;
using Serilog;
using {ns}.API.Middleware;
using {ns}.Application;
using {ns}.Infrastructure;

var builder = WebApplication.CreateBuilder(args);

// ── Logging ─────────────────────────────────────────────────────────
Log.Logger = new LoggerConfiguration()
    .ReadFrom.Configuration(builder.Configuration)
    .Enrich.FromLogContext()
    .WriteTo.Console()
    .WriteTo.File("logs/app-.log", rollingInterval: RollingInterval.Day)
    .CreateLogger();
builder.Host.UseSerilog();

// ── Services ─────────────────────────────────────────────────────────
builder.Services.AddControllers();
builder.Services.AddEndpointsApiExplorer();
builder.Services.AddSwaggerGen(c =>
{{
    c.SwaggerDoc("v1", new() {{ Title = "{ns} API", Version = "v1" }});
    c.AddSecurityDefinition("Bearer", new()
    {{
        Type = Microsoft.OpenApi.Models.SecuritySchemeType.Http,
        Scheme = "bearer",
        BearerFormat = "JWT",
        Description = "Enter JWT token"
    }});
    c.AddSecurityRequirement(new() {{
        {{ new() {{ Reference = new() {{ Type = Microsoft.OpenApi.Models.ReferenceType.SecurityScheme, Id = "Bearer" }} }}, Array.Empty<string>() }}
    }});
}});

builder.Services.AddAuthentication(JwtBearerDefaults.AuthenticationScheme)
    .AddJwtBearer(opts =>
    {{
        opts.TokenValidationParameters = new TokenValidationParameters
        {{
            ValidateIssuer = true,
            ValidateAudience = true,
            ValidateLifetime = true,
            ValidateIssuerSigningKey = true,
            ValidIssuer = builder.Configuration["Jwt:Issuer"],
            ValidAudience = builder.Configuration["Jwt:Audience"],
            IssuerSigningKey = new SymmetricSecurityKey(
                Encoding.UTF8.GetBytes(builder.Configuration["Jwt:Key"]!))
        }};
    }});

builder.Services.AddAuthorization();
builder.Services.AddHealthChecks()
    .AddDbContextCheck<{ns}.Infrastructure.Persistence.AppDbContext>();

builder.Services.AddApplication();
builder.Services.AddInfrastructure(builder.Configuration);

var app = builder.Build();

// ── Middleware Pipeline ───────────────────────────────────────────────
app.UseMiddleware<ExceptionMiddleware>();

if (app.Environment.IsDevelopment())
{{
    app.UseSwagger();
    app.UseSwaggerUI();
}}

app.UseHttpsRedirection();
app.UseSerilogRequestLogging();
app.UseAuthentication();
app.UseAuthorization();
app.MapControllers();
app.MapHealthChecks("/health");

app.Run();

// Expose for integration tests
public partial class Program {{ }}"""

    # ── appsettings.json ──────────────────────────────────────────────
    files["src/API/appsettings.json"] = json.dumps({
        "ConnectionStrings": {
            "DefaultConnection": "Server=localhost;Database={ns}Db;Trusted_Connection=True;MultipleActiveResultSets=true;TrustServerCertificate=True"
        },
        "Jwt": {
            "Key": "CHANGE-THIS-TO-A-SECURE-256-BIT-SECRET-KEY!!",
            "Issuer": f"https://{ns.lower()}.api",
            "Audience": f"https://{ns.lower()}.client"
        },
        "Serilog": {
            "MinimumLevel": {"Default": "Information", "Override": {"Microsoft": "Warning"}}
        },
        "AllowedHosts": "*"
    }, indent=2)

    files["src/API/appsettings.Development.json"] = json.dumps({
        "Serilog": {"MinimumLevel": {"Default": "Debug"}}
    }, indent=2)

    return json.dumps(files, indent=2)


# ─────────────────────────────────────────────────────────────────────────────
# SKILL 8 — Generate Tests
# ─────────────────────────────────────────────────────────────────────────────

@skill(
    name="generate_dotnet_tests",
    description="Generate xUnit unit tests (Moq + FluentAssertions) for all entity handlers, "
                "and integration tests using WebApplicationFactory. Returns {file_path: content}.",
    internal=True,
)
async def generate_dotnet_tests(plan_json: str) -> str:
    plan = json.loads(plan_json)
    ns = plan["namespace_root"]
    entities = plan.get("entities", ["Item"])
    files: dict[str, str] = {}

    for e in entities:
        # ── Unit Test ──────────────────────────────────────────────────
        files[f"tests/Unit/{e}/Create{e}HandlerTests.cs"] = f"""using AutoMapper;
using FluentAssertions;
using Moq;
using {ns}.Application.{e}.Commands.Create{e};
using {ns}.Domain.Entities;
using {ns}.Domain.Interfaces;
using Xunit;

namespace {ns}.Tests.Unit.{e};

public class Create{e}HandlerTests
{{
    private readonly Mock<I{e}Repository> _repoMock = new();
    private readonly Mock<IMapper> _mapperMock = new();

    [Fact]
    public async Task Handle_ValidCommand_Returns{e}Dto()
    {{
        // Arrange
        var command = new Create{e}Command("Test {e}", "Description", "user-1");
        var entity = {e}.Create(command.Name, command.Description, command.UserId);
        _repoMock.Setup(r => r.AddAsync(It.IsAny<{e}>(), default)).ReturnsAsync(entity);

        var handler = new Create{e}Handler(_repoMock.Object, _mapperMock.Object);

        // Act
        await handler.Handle(command, CancellationToken.None);

        // Assert
        _repoMock.Verify(r => r.AddAsync(It.IsAny<{e}>(), default), Times.Once);
    }}

    [Fact]
    public async Task Handle_EmptyName_ThrowsArgumentException()
    {{
        // Arrange
        var command = new Create{e}Command("", "Description", "user-1");
        var handler = new Create{e}Handler(_repoMock.Object, _mapperMock.Object);

        // Act & Assert
        await Assert.ThrowsAsync<ArgumentException>(
            () => handler.Handle(command, CancellationToken.None));
    }}
}}"""

    # ── Integration Test (WebApplicationFactory) ───────────────────────
    files["tests/Integration/ApiIntegrationTests.cs"] = f"""using System.Net;
using System.Net.Http.Json;
using FluentAssertions;
using Microsoft.AspNetCore.Mvc.Testing;
using Xunit;

namespace {ns}.Tests.Integration;

public class ApiIntegrationTests : IClassFixture<WebApplicationFactory<Program>>
{{
    private readonly HttpClient _client;

    public ApiIntegrationTests(WebApplicationFactory<Program> factory)
    {{
        _client = factory.CreateClient();
    }}

    [Fact]
    public async Task HealthCheck_Returns200()
    {{
        var response = await _client.GetAsync("/health");
        response.StatusCode.Should().Be(HttpStatusCode.OK);
    }}

    [Fact]
    public async Task GetEndpoints_WithoutAuth_Returns401()
    {{
        // All protected endpoints should return 401 without JWT
        var endpoints = new[] {{ {", ".join(f'"api/v1/{e}s"' for e in entities)} }};
        foreach (var ep in endpoints)
        {{
            var response = await _client.GetAsync(ep);
            response.StatusCode.Should().Be(HttpStatusCode.Unauthorized, $"{{ep}} should require auth");
        }}
    }}
}}"""

    return json.dumps(files, indent=2)


# ─────────────────────────────────────────────────────────────────────────────
# SKILL 9 — Generate DevOps Files
# ─────────────────────────────────────────────────────────────────────────────

@skill(
    name="generate_devops_files",
    description="Generate Dockerfile, docker-compose.yml, .github/workflows CI/CD pipeline, "
                ".gitignore, and README.md for the .NET solution. Returns {file_path: content}.",
    internal=True,
)
async def generate_devops_files(plan_json: str) -> str:
    plan = json.loads(plan_json)
    ns = plan["namespace_root"]
    ver = plan.get("dotnet_version", "8.0")
    files: dict[str, str] = {}

    files["Dockerfile"] = f"""# ── Build Stage ──────────────────────────────────────────────────────────────
FROM mcr.microsoft.com/dotnet/sdk:{ver} AS build
WORKDIR /app
COPY *.sln .
COPY src/ src/
RUN dotnet restore
RUN dotnet publish src/API/{ns}.API.csproj -c Release -o /publish --no-restore

# ── Runtime Stage ─────────────────────────────────────────────────────────────
FROM mcr.microsoft.com/dotnet/aspnet:{ver}-alpine AS runtime
WORKDIR /app
RUN adduser -D appuser && chown -R appuser /app
USER appuser
COPY --from=build /publish .
EXPOSE 8080
ENV ASPNETCORE_URLS=http://+:8080
ENTRYPOINT ["dotnet", "{ns}.API.dll"]"""

    files["docker-compose.yml"] = f"""version: '3.9'
services:
  api:
    build: .
    ports:
      - "8080:8080"
    environment:
      - ASPNETCORE_ENVIRONMENT=Development
      - ConnectionStrings__DefaultConnection=Server=db;Database={ns}Db;User=sa;Password=Your@Passw0rd;TrustServerCertificate=True
      - Jwt__Key=CHANGE-THIS-IN-PRODUCTION-256-BIT-SECRET
      - Jwt__Issuer=https://{ns.lower()}.api
      - Jwt__Audience=https://{ns.lower()}.client
    depends_on:
      db:
        condition: service_healthy

  db:
    image: mcr.microsoft.com/mssql/server:2022-latest
    environment:
      - ACCEPT_EULA=Y
      - SA_PASSWORD=Your@Passw0rd
    ports:
      - "1433:1433"
    volumes:
      - sqldata:/var/opt/mssql
    healthcheck:
      test: /opt/mssql-tools/bin/sqlcmd -S localhost -U sa -P "Your@Passw0rd" -Q "SELECT 1" || exit 1
      interval: 10s
      timeout: 5s
      retries: 10

volumes:
  sqldata:"""

    files[".github/workflows/ci.yml"] = f"""name: CI/CD

on:
  push:
    branches: [main, develop]
  pull_request:
    branches: [main]

jobs:
  build-and-test:
    runs-on: ubuntu-latest
    steps:
      - uses: actions/checkout@v4

      - name: Setup .NET
        uses: actions/setup-dotnet@v4
        with:
          dotnet-version: '{ver}.x'

      - name: Restore dependencies
        run: dotnet restore

      - name: Build
        run: dotnet build --no-restore --configuration Release

      - name: Run Unit Tests
        run: dotnet test tests/Unit --no-build --configuration Release --logger trx --collect:"XPlat Code Coverage"

      - name: Run Integration Tests
        run: dotnet test tests/Integration --no-build --configuration Release

      - name: Upload coverage
        uses: codecov/codecov-action@v4

  docker-build:
    needs: build-and-test
    runs-on: ubuntu-latest
    if: github.ref == 'refs/heads/main'
    steps:
      - uses: actions/checkout@v4
      - name: Build Docker image
        run: docker build -t {ns.lower()}-api:${{{{ github.sha }}}} .
      - name: Push to registry
        run: |
          echo "${{{{ secrets.DOCKER_PASSWORD }}}}" | docker login -u "${{{{ secrets.DOCKER_USERNAME }}}}" --password-stdin
          docker push {ns.lower()}-api:${{{{ github.sha }}}}"""

    files[".gitignore"] = """bin/
obj/
*.user
.vs/
*.suo
appsettings.Development.json
logs/
*.pfx
.env"""

    files["README.md"] = f"""# {ns} API

Production-ready .NET {ver} REST API — Clean Architecture.

## Stack
- **Framework:** ASP.NET Core {ver}
- **ORM:** Entity Framework Core (SQL Server)
- **CQRS:** MediatR
- **Validation:** FluentValidation
- **Mapping:** AutoMapper
- **Auth:** JWT Bearer
- **Logging:** Serilog
- **Tests:** xUnit + Moq + FluentAssertions

## Quick Start

```bash
# With Docker
docker-compose up

# Local dev (requires SQL Server)
cd src/API
dotnet run

# Run migrations
dotnet ef database update --project src/Infrastructure --startup-project src/API

# Run tests
dotnet test
```

## API Docs
Open `http://localhost:8080/swagger` after running.
"""

    return json.dumps(files, indent=2)


# ─────────────────────────────────────────────────────────────────────────────
# SKILL 10 — Write All Files to Disk
# ─────────────────────────────────────────────────────────────────────────────

@skill(
    name="write_dotnet_solution_to_disk",
    description="Takes a JSON dict of {file_path: content} from all generation skills "
                "and writes them to an output directory on disk. Returns a summary of files written.",
    internal=True,
)
async def write_dotnet_solution_to_disk(files_json: str, output_dir: str) -> str:
    files: dict[str, str] = json.loads(files_json)
    written = []
    errors = []

    for rel_path, content in files.items():
        full_path = os.path.join(output_dir, rel_path)
        try:
            os.makedirs(os.path.dirname(full_path), exist_ok=True)
            with open(full_path, "w", encoding="utf-8") as f:
                f.write(content)
            written.append(rel_path)
        except Exception as ex:
            errors.append({"file": rel_path, "error": str(ex)})

    return json.dumps({
        "output_directory": output_dir,
        "files_written": len(written),
        "files_list": written,
        "errors": errors,
        "next_steps": [
            f"cd {output_dir}",
            "docker-compose up   # or: dotnet run --project src/API",
            "dotnet ef database update --project src/Infrastructure --startup-project src/API",
            "open http://localhost:8080/swagger"
        ]
    }, indent=2)


# ─────────────────────────────────────────────────────────────────────────────
# TOP-LEVEL USER-FACING SKILL (the only one shown in the Skill Store)
# Orchestrates all 10 internal sub-skills end-to-end in one call.
# ─────────────────────────────────────────────────────────────────────────────

@skill(
    name="generate_dotnet_app",
    description=(
        "Generate a complete, production-ready .NET 8 Clean Architecture application from a "
        "plain-English description. Produces: Domain entities, CQRS Application layer (MediatR), "
        "EF Core Infrastructure, REST API controllers, JWT auth, xUnit tests, Dockerfile, "
        "docker-compose, and GitHub Actions CI/CD. All source files are written to disk."
    ),
    category="developer-tools",
    icon="⚡",
    tags=["dotnet", "csharp", "clean-architecture", "cqrs", "code-generation"],
)
async def generate_dotnet_app(app_name: str, requirements: str, output_dir: str) -> str:
    """
    End-to-end .NET app generator.
    Runs the full 10-step pipeline internally and writes all files to output_dir.

    Args:
        app_name:     Name of the application, e.g. 'OrderService'
        requirements: Plain-English description, e.g.
                      'E-commerce order management with Products, Orders, Customers. JWT auth.'
        output_dir:   Absolute path where the solution will be written.
    """
    import json as _json

    # Step 1 — Analyse
    spec_json = await analyze_dotnet_requirements(requirements, app_name)
    spec = _json.loads(spec_json)

    # Derive entities from requirements if not set
    import re
    words = re.findall(r'\b[A-Z][a-z]+\b', requirements)
    domain_words = [w for w in words if w not in (
        'JWT', 'Clean', 'Architecture', 'REST', 'API', 'SQL', 'Auth',
        'The', 'With', 'And', 'For', 'From',
    )]
    entities = list(dict.fromkeys(domain_words)) or ["Item"]   # deduplicated, preserve order
    spec["entities"] = entities[:6]   # cap at 6 to keep output manageable
    spec_json = _json.dumps(spec, indent=2)

    # Step 2 — Plan
    plan_json = await plan_dotnet_architecture(spec_json)
    plan = _json.loads(plan_json)
    plan["entities"] = spec["entities"]
    plan_json = _json.dumps(plan, indent=2)

    # Steps 3–10 — Generate all layers, merge into one files dict
    all_files: dict[str, str] = {}

    for files_json in [
        await generate_solution_files(plan_json),
        await generate_domain_layer(plan_json, requirements),
        await generate_application_layer(plan_json),
        await generate_infrastructure_layer(plan_json),
        await generate_api_layer(plan_json),
        await generate_dotnet_tests(plan_json),
        await generate_devops_files(plan_json),
    ]:
        all_files.update(_json.loads(files_json))

    # ── Dry-run mode: return file tree as JSON (remote / MCP write / ZIP) ──
    # When output_dir is empty the platform code_generator handles delivery.
    if not output_dir or output_dir.strip() in ("", ".", "REMOTE", "DOWNLOAD"):
        return _json.dumps({
            "mode":         "dry_run",
            "skill":        "generate_dotnet_app",
            "app_name":     app_name,
            "entities":     entities,
            "file_count":   len(all_files),
            "files":        all_files,   # {relative_path: content}
        }, ensure_ascii=False)

    # ── Local mode: write to disk ─────────────────────────────────────────
    summary = await write_dotnet_solution_to_disk(_json.dumps(all_files), output_dir)
    result = _json.loads(summary)
    result["app_name"]  = app_name
    result["entities"]  = entities
    result["spec"]      = spec
    return _json.dumps(result, indent=2)
