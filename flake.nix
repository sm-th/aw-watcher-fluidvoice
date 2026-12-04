{
  description = "Import macOS FluidVoice speech history into ActivityWatch";

  inputs.nixpkgs.url = "github:NixOS/nixpkgs/nixpkgs-unstable";

  outputs = { nixpkgs, ... }:
    let
      inherit (nixpkgs) lib;
      project = (builtins.fromTOML (builtins.readFile ./pyproject.toml)).project;
      src = lib.fileset.toSource {
        root = ./.;
        fileset = lib.fileset.unions [
          ./pyproject.toml
          (lib.fileset.fileFilter (file: file.hasExt "py") ./aw_watcher_fluidvoice)
        ];
      };
    in
    {
      packages = lib.genAttrs [ "aarch64-darwin" "x86_64-darwin" ] (system:
        let
          python = nixpkgs.legacyPackages.${system}.python3Packages;
          watcher = python.buildPythonApplication {
            pname = project.name;
            inherit (project) version;
            inherit src;
            pyproject = true;
            build-system = [ python.setuptools ];
            pythonImportsCheck = [ "aw_watcher_fluidvoice.__main__" ];
            meta.mainProgram = project.name;
          };
        in
        {
          aw-watcher-fluidvoice = watcher;
          default = watcher;
        });
    };
}
