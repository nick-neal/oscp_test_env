<?php
require __DIR__ . '/config.php';

$q = isset($_GET['q']) ? (string) $_GET['q'] : '';
$rows = [];
$error = false;
if ($q !== '') {
    $db = catalogue_db();
    $sql = "SELECT sku, name, material FROM parts WHERE visible = 1 AND name LIKE '%" . $q . "%' ORDER BY name";
    $res = $db->query($sql);
    if ($res === false) {
        $error = true;
    } elseif ($res instanceof mysqli_result) {
        while ($r = $res->fetch_row()) {
            $rows[] = $r;
        }
    }
}
?>
<!doctype html>
<html lang="en">
<head>
  <meta charset="utf-8">
  <title>Parts catalogue - Northgate Foundry</title>
  <link rel="stylesheet" href="/style.css">
</head>
<body>
<header>
  <div class="brand">Northgate Foundry</div>
  <nav><a href="/">Home</a><a href="/search.php">Parts catalogue</a></nav>
</header>
<main>
  <h1>Parts catalogue</h1>
  <form action="/search.php" method="get">
    <input type="text" name="q" value="<?= htmlspecialchars($q) ?>" placeholder="part name">
    <button type="submit">Search</button>
  </form>
<?php if ($error): ?>
  <p class="error">The search failed. Please try again.</p>
<?php elseif ($q !== '' && !$rows): ?>
  <p>No parts found.</p>
<?php elseif ($rows): ?>
  <table>
    <tr><th>SKU</th><th>Part</th><th>Material</th></tr>
    <?php foreach ($rows as $r): ?>
    <tr><td><?= htmlspecialchars((string) $r[0]) ?></td><td><?= htmlspecialchars((string) $r[1]) ?></td><td><?= htmlspecialchars((string) $r[2]) ?></td></tr>
    <?php endforeach; ?>
  </table>
<?php endif; ?>
</main>
<footer>&copy; Northgate Foundry Ltd &middot; support@foundry.lab</footer>
</body>
</html>
