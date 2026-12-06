<?php
// Simple page router: index.php?page=<file in pages/>
$page = isset($_GET['page']) ? (string) $_GET['page'] : 'home.php';

// Keep visitors inside the pages folder.
$page = str_replace('../', '', $page);
$path = __DIR__ . '/pages/' . $page;
?>
<!doctype html>
<html lang="en">
<head>
  <meta charset="utf-8">
  <title>Orchard Valley Co-op</title>
  <link rel="stylesheet" href="/assets/style.css">
</head>
<body>
<header>
  <div class="brand">Orchard Valley Co-op</div>
  <nav>
    <a href="/index.php?page=home.php">Home</a>
    <a href="/index.php?page=about.php">About</a>
    <a href="/index.php?page=produce.php">This season</a>
    <a href="/index.php?page=contact.php">Contact</a>
  </nav>
</header>
<main>
<?php
if (is_file($path)) {
    include $path;
} else {
    echo '<p>Sorry, that page could not be found.</p>';
}
?>
</main>
<footer>&copy; Orchard Valley Growers' Co-operative</footer>
</body>
</html>
