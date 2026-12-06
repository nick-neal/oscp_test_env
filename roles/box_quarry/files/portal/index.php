<?php
require __DIR__ . '/includes/config.php';
$db = portal_db();
$rows = $db->query('SELECT id, name, price FROM products ORDER BY id');
$build = trim((string) @file_get_contents('/etc/portal/build-id'));
?>
<!doctype html>
<html lang="en">
<head>
  <meta charset="utf-8">
  <title>Quarry Logistics - Customer Portal</title>
  <link rel="stylesheet" href="/assets/style.css">
</head>
<body>
<!-- portal build: <?= htmlspecialchars($build) ?> -->
<header>
  <h1>Customer Portal</h1>
  <nav><a href="/">Catalogue</a></nav>
</header>
<main>
  <h2>Product catalogue</h2>
  <table>
    <tr><th>Product</th><th>Price / tonne</th><th></th></tr>
    <?php while ($rows && ($r = $rows->fetch_assoc())): ?>
    <tr>
      <td><?= htmlspecialchars((string) $r['name']) ?></td>
      <td>$<?= htmlspecialchars((string) $r['price']) ?></td>
      <td><a href="product.php?id=<?= (int) $r['id'] ?>">Details</a></td>
    </tr>
    <?php endwhile; ?>
  </table>
</main>
<footer>Quarry Logistics customer portal &middot; v2.3.1</footer>
</body>
</html>
