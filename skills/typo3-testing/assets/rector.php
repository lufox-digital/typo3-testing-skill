<?php

declare(strict_types=1);

/*
 * Rector Configuration for TYPO3 Extensions
 *
 * Run check: Build/Scripts/runTests.sh -s rector -n
 * Run fix:   Build/Scripts/runTests.sh -s rector
 *
 * CUSTOMIZATION REQUIRED:
 * - Adjust paths for your extension structure
 * - Update withPhpVersion() and withPhpSets() to match your minimum PHP requirement
 * - Update TYPO3 level set to match your minimum TYPO3 version
 */

use Rector\CodingStyle\Rector\Catch_\CatchExceptionNameMatchingTypeRector;
use Rector\Config\RectorConfig;
use Rector\DeadCode\Rector\ClassMethod\RemoveUnusedPrivateMethodParameterRector;
use Rector\DeadCode\Rector\ClassMethod\RemoveUselessParamTagRector;
use Rector\DeadCode\Rector\ClassMethod\RemoveUselessReturnTagRector;
use Rector\DeadCode\Rector\Property\RemoveUselessVarTagRector;
use Rector\Php80\Rector\Class_\ClassPropertyAssignToConstructorPromotionRector;
use Rector\Set\ValueObject\SetList;
use Rector\ValueObject\PhpVersion;
use Ssch\TYPO3Rector\Notifications\Christmas2026;
use Ssch\TYPO3Rector\Set\Typo3LevelSetList;

return RectorConfig::configure()
    // Paths to process
    ->withPaths([
        __DIR__ . '/Classes',
        __DIR__ . '/Configuration',
        __DIR__ . '/Tests',
    ])

    // PHPStan configuration for better type inference
    // ->withPHPStanConfigs([__DIR__ . '/phpstan.neon'])

    // Target PHP version: no rule adds syntax that needs a newer PHP
    ->withPhpVersion(PhpVersion::PHP_82)

    // PHP version migration (adjust to your minimum PHP version).
    // Not LevelSetList::UP_TO_PHP_*: these sets are empty from Rector 2.9.7 on.
    ->withPhpSets(php82: true)

    // Import and organize use statements
    ->withImportNames(removeUnusedImports: true)

    // Define rule sets to apply
    ->withSets([
        // Code quality improvements
        SetList::CODE_QUALITY,
        SetList::CODING_STYLE,
        SetList::DEAD_CODE,
        SetList::PRIVATIZATION,
        SetList::TYPE_DECLARATION,

        // TYPO3 version migration (adjust to your minimum TYPO3 version)
        // Options: UP_TO_TYPO3_12, UP_TO_TYPO3_13
        Typo3LevelSetList::UP_TO_TYPO3_13,
    ])

    ->withSkip([
        // Paths to skip
        __DIR__ . '/ext_emconf.php',
        __DIR__ . '/.Build',

        // Not a migration: prints a donation notice and ends the run with exit code 1
        // (ssch/typo3-rector 2.16.0 and 3.19.0)
        Christmas2026::class,

        // Rules that may cause issues or conflict with the coding style

        // Exception naming can be intentional
        CatchExceptionNameMatchingTypeRector::class,

        // Constructor promotion can reduce readability for complex classes
        ClassPropertyAssignToConstructorPromotionRector::class,

        // PHPDoc tags may be needed for IDE support or documentation
        RemoveUselessParamTagRector::class,
        RemoveUselessReturnTagRector::class,
        RemoveUselessVarTagRector::class,

        // Private method parameters may be intentionally unused for interface compatibility
        RemoveUnusedPrivateMethodParameterRector::class,
    ]);
