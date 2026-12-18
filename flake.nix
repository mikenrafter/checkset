{
  description = "Portable project checks for change size, comments, structure and naming";

  inputs.nixpkgs.url = "github:NixOS/nixpkgs/nixos-26.05";

  outputs = { self, nixpkgs }:
    let
      systems = [ "x86_64-linux" "aarch64-linux" "x86_64-darwin" "aarch64-darwin" ];
      eachSystem = nixpkgs.lib.genAttrs systems;
    in {
      packages = eachSystem (system:
        let pkgs = import nixpkgs { inherit system; };
        in {
          checkset = pkgs.stdenvNoCC.mkDerivation {
            pname = "checkset";
            version = "0.1.0";
            src = self;
            nativeBuildInputs = [ pkgs.makeWrapper ];
            nativeCheckInputs = [ pkgs.python313 pkgs.git ];
            doCheck = true;
            postPatch = "patchShebangs checkset scripts";
            checkPhase = ''
              runHook preCheck
              export HOME="$TMPDIR/home"
              mkdir -p "$HOME"
              python3 -I -m unittest discover -s scripts/tests
              runHook postCheck
            '';
            installPhase = ''
              runHook preInstall
              mkdir -p "$out/libexec/checkset" "$out/bin"
              cp checkset "$out/libexec/checkset/"
              cp -r scripts "$out/libexec/checkset/"
              makeWrapper ${pkgs.python313}/bin/python3 "$out/bin/checkset" \
                --add-flags "-I $out/libexec/checkset/checkset" \
                --prefix PATH : ${pkgs.lib.makeBinPath [ pkgs.git ]} \
                --run 'export CHECKSET_DART_HELPER="''${CHECKSET_DART_HELPER:-''${XDG_CACHE_HOME:-$HOME/.cache}/checkset/dart-helper}"'
              runHook postInstall
            '';
            meta = {
              description = "Portable project checks for change size, comments, structure and naming";
              license = pkgs.lib.licenses.mit;
              mainProgram = "checkset";
              platforms = systems;
            };
          };
          default = self.packages.${system}.checkset;
        });
      checks = eachSystem (system: { suite = self.packages.${system}.checkset; });
    };
}
